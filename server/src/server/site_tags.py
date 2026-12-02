"""Site tags: labels an owner puts on sites to group them.

A tag is plain text on a site, with no tag entity of its own: the tags an owner
uses are whatever their sites carry. Tags belong to the site, not to a
deployment, so they survive redeploys and go away with the site.
"""

import re
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass

MAX_TAGS_PER_SITE = 10
_TAG = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")


class InvalidTags(ValueError):
    pass


@dataclass(frozen=True)
class TagUsage:
    tag: str
    site_count: int


def normalize_tags(raw_tags: Iterable[str]) -> list[str]:
    """Lowercase, drop a leading #, dedupe and sort. Anything still invalid is rejected."""
    tags = {raw.strip().lower().removeprefix("#") for raw in raw_tags}
    invalid = sorted(tag for tag in tags if not _TAG.fullmatch(tag))
    if invalid:
        quoted = ", ".join(f"'{tag}'" for tag in invalid)
        raise InvalidTags(
            f"Invalid tag {quoted}. Use lowercase letters, numbers and dashes, up to 32 characters."
        )
    if len(tags) > MAX_TAGS_PER_SITE:
        raise InvalidTags(f"A site can have up to {MAX_TAGS_PER_SITE} tags.")
    return sorted(tags)


def _site_tags(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE site_tags (
        site_name TEXT NOT NULL,
        tag TEXT NOT NULL,
        PRIMARY KEY (site_name, tag),
        FOREIGN KEY (site_name) REFERENCES sites(name) ON DELETE CASCADE)""")


class SiteTags:
    """Reads and writes tags. Callers check site ownership first."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def for_sites(self, site_names: list[str]) -> dict[str, list[str]]:
        tags: dict[str, list[str]] = {name: [] for name in site_names}
        if not site_names:
            return tags
        placeholders = ",".join("?" * len(site_names))
        rows = self._conn.execute(
            f"SELECT site_name, tag FROM site_tags WHERE site_name IN ({placeholders}) "
            "ORDER BY tag",
            site_names,
        ).fetchall()
        for row in rows:
            tags[row["site_name"]].append(row["tag"])
        return tags

    def replace(self, site_name: str, raw_tags: Iterable[str]) -> list[str]:
        tags = normalize_tags(raw_tags)
        self._conn.execute("DELETE FROM site_tags WHERE site_name = ?", (site_name,))
        self._conn.executemany(
            "INSERT INTO site_tags (site_name, tag) VALUES (?, ?)",
            [(site_name, tag) for tag in tags],
        )
        return tags

    def in_use(self, owner_id: int) -> list[TagUsage]:
        """Every tag on the owner's sites, most used first."""
        rows = self._conn.execute(
            "SELECT tag, COUNT(*) AS site_count FROM site_tags "
            "JOIN sites ON sites.name = site_tags.site_name "
            "WHERE sites.owner_id = ? GROUP BY tag ORDER BY site_count DESC, tag",
            (owner_id,),
        ).fetchall()
        return [TagUsage(row["tag"], row["site_count"]) for row in rows]
