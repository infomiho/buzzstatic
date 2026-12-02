import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { addTags, listTags, parseTags, removeTags, setTags, showTags } from "./tags.js";
import { list } from "./list.js";

const cliOptions = { server: "https://buzz.example.com", token: "session-token" };

function site(name: string, tags?: string[]) {
  return {
    name,
    last_deployed_at: "2026-12-01T10:00:00",
    size_bytes: 100,
    private: false,
    ...(tags ? { tags } : {}),
  };
}

function sentTags(callIndex: number): string[] {
  return JSON.parse(String(fetchMock.mock.calls[callIndex][1]?.body)).tags;
}

const fetchMock = vi.fn<typeof fetch>();

describe("tags commands", () => {
  const originalCwd = process.cwd();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
    vi.spyOn(console, "log").mockImplementation(() => undefined);
    vi.spyOn(console, "error").mockImplementation(() => undefined);
  });

  afterEach(() => {
    process.chdir(originalCwd);
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("splits commas and mirrors the server's lowercase and # handling", () => {
    expect(parseTags(["#Docs,client", " preview "])).toEqual(["docs", "client", "preview"]);
  });

  it("shows the tags of the site in CNAME", async () => {
    const directory = mkdtempSync(join(tmpdir(), "buzz-tags-test-"));
    writeFileSync(join(directory, "CNAME"), "docs\n");
    process.chdir(directory);
    fetchMock.mockResolvedValueOnce(Response.json([site("docs", ["docs", "wasp"])]));

    await showTags({}, cliOptions);

    expect(console.log).toHaveBeenCalledWith("docs: docs, wasp");
  });

  it("adds tags to the ones the site already has", async () => {
    fetchMock
      .mockResolvedValueOnce(Response.json([site("docs", ["docs"])]))
      .mockResolvedValueOnce(Response.json({ tags: ["docs", "preview", "wasp"] }));

    await addTags(["preview,wasp"], { site: "docs" }, cliOptions);

    expect(fetchMock.mock.calls[1][0]).toBe("https://buzz.example.com/sites/docs/tags");
    expect(fetchMock.mock.calls[1][1]?.method).toBe("PUT");
    expect(sentTags(1)).toEqual(["docs", "preview", "wasp"]);
    expect(console.log).toHaveBeenCalledWith("docs: docs, preview, wasp");
  });

  it("removes only the named tags", async () => {
    fetchMock
      .mockResolvedValueOnce(Response.json([site("docs", ["docs", "preview"])]))
      .mockResolvedValueOnce(Response.json({ tags: ["docs"] }));

    await removeTags(["#Preview"], { site: "docs" }, cliOptions);

    expect(sentTags(1)).toEqual(["docs"]);
  });

  it("clears the tags when set gets none", async () => {
    fetchMock
      .mockResolvedValueOnce(Response.json([site("docs", ["docs"])]))
      .mockResolvedValueOnce(Response.json({ tags: [] }));

    await setTags([], { site: "docs" }, cliOptions);

    expect(sentTags(1)).toEqual([]);
    expect(console.log).toHaveBeenCalledWith("docs: no tags");
  });

  it("reports the server's reason for rejecting a tag", async () => {
    fetchMock
      .mockResolvedValueOnce(Response.json([site("docs", [])]))
      .mockResolvedValueOnce(Response.json({ detail: "Invalid tag 'a b'." }, { status: 400 }));

    await expect(addTags(["a b"], { site: "docs" }, cliOptions)).rejects.toThrow("Invalid tag 'a b'.");
  });

  it("does not write to a site that does not exist", async () => {
    fetchMock.mockResolvedValueOnce(Response.json([site("docs", [])]));

    await expect(addTags(["docs"], { site: "missing" }, cliOptions)).rejects.toThrow(
      "Site 'missing' not found"
    );
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("explains when the server is too old for tags", async () => {
    fetchMock.mockResolvedValueOnce(Response.json([site("docs")]));

    await expect(addTags(["docs"], { site: "docs" }, cliOptions)).rejects.toThrow(
      "This Buzz server does not support tags"
    );
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("lists every tag in use, most used first", async () => {
    fetchMock.mockResolvedValueOnce(
      Response.json([site("docs", ["docs", "wasp"]), site("docs-next", ["docs"]), site("cv", [])])
    );

    await listTags(cliOptions);

    expect(vi.mocked(console.log).mock.calls.map(([line]) => line)).toEqual([
      "TAG   SITES",
      "docs  2",
      "wasp  1",
    ]);
  });
});

describe("list --tag", () => {
  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
    vi.spyOn(console, "log").mockImplementation(() => undefined);
    vi.spyOn(console, "error").mockImplementation(() => undefined);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("lists only sites that have every given tag", async () => {
    fetchMock.mockResolvedValueOnce(
      Response.json([
        site("docs", ["docs", "wasp"]),
        site("docs-next", ["docs", "preview"]),
        site("blog", ["blog"]),
      ])
    );

    await list(cliOptions, { tag: ["docs", "#Preview"] });

    const lines = vi.mocked(console.log).mock.calls.map(([line]) => line);
    expect(lines).toHaveLength(3);
    expect(lines[1]).toMatch(/^docs-next .* docs, preview$/);
    expect(lines[2]).toBe("\n1 of 3 sites tagged docs and preview");
  });

  it("says when no site has the tags", async () => {
    fetchMock.mockResolvedValueOnce(Response.json([site("docs", ["docs"])]));

    await list(cliOptions, { tag: ["blog"] });

    expect(console.log).toHaveBeenCalledWith("No sites tagged blog");
  });
});
