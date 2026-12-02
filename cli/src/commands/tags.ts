import { Command } from "commander";
import {
  CliError,
  isRecord,
  isSiteArray,
  requestJson,
  sessionOnly,
  type CliOptions,
  type Site,
  type Target,
} from "../client.js";
import { announcedTarget } from "../target.js";
import { resolveCurrentSite } from "../site.js";

interface SiteOption {
  site?: string;
}

interface TaggedSite extends Site {
  tags: string[];
}

interface TagsState {
  tags: string[];
}

function isTagsState(value: unknown): value is TagsState {
  return (
    isRecord(value) &&
    Array.isArray(value.tags) &&
    value.tags.every((tag) => typeof tag === "string")
  );
}

/** Splits "a,b c" style arguments and mirrors the server's lowercase and # handling. */
export function parseTags(values: string[]): string[] {
  return values
    .flatMap((value) => value.split(","))
    .map((tag) => tag.trim().toLowerCase().replace(/^#/, ""))
    .filter(Boolean);
}

export function formatTags(tags: string[]): string {
  return tags.length ? tags.join(", ") : "no tags";
}

/** Servers before tags omit the field, so its absence means no support rather than no tags. */
export function requireTagSupport(sites: Site[]): TaggedSite[] {
  if (sites.some((site) => !Array.isArray(site.tags))) {
    throw new CliError(
      "This Buzz server does not support tags",
      "Upgrade the server to use tags"
    );
  }
  return sites as TaggedSite[];
}

export async function listTaggedSites(target: Target): Promise<TaggedSite[]> {
  const sites = await requestJson(
    "/sites",
    { guard: isSiteArray, invalid: "Server returned an invalid site response" },
    {},
    { target }
  );
  return requireTagSupport(sites);
}

async function currentSite(name: string, target: Target): Promise<TaggedSite> {
  const site = (await listTaggedSites(target)).find((candidate) => candidate.name === name);
  if (!site) throw new CliError(`Site '${name}' not found`);
  return site;
}

async function replaceTags(site: string, tags: string[], target: Target): Promise<string[]> {
  const state = await requestJson(
    `/sites/${encodeURIComponent(site)}/tags`,
    { guard: isTagsState, invalid: "Server returned an invalid tags response" },
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tags }),
    },
    {
      target,
      errors: {
        forbidden: sessionOnly("change tags"),
        notFound: `Site '${site}' not found`,
        fallback: "Could not save the tags",
      },
    }
  );
  return state.tags;
}

function printTags(site: string, tags: string[]): void {
  console.log(`${site}: ${formatTags(tags)}`);
}

export async function showTags(options: SiteOption, cliOptions: CliOptions = {}): Promise<void> {
  const name = resolveCurrentSite(options.site);
  const site = await currentSite(name, announcedTarget(cliOptions));
  printTags(name, site.tags);
}

export async function addTags(
  values: string[],
  options: SiteOption,
  cliOptions: CliOptions = {}
): Promise<void> {
  const target = announcedTarget(cliOptions);
  const name = resolveCurrentSite(options.site);
  const site = await currentSite(name, target);
  printTags(name, await replaceTags(name, [...site.tags, ...parseTags(values)], target));
}

export async function removeTags(
  values: string[],
  options: SiteOption,
  cliOptions: CliOptions = {}
): Promise<void> {
  const target = announcedTarget(cliOptions);
  const name = resolveCurrentSite(options.site);
  const site = await currentSite(name, target);
  const removed = parseTags(values);
  const tags = site.tags.filter((tag) => !removed.includes(tag));
  printTags(name, await replaceTags(name, tags, target));
}

export async function setTags(
  values: string[],
  options: SiteOption,
  cliOptions: CliOptions = {}
): Promise<void> {
  const target = announcedTarget(cliOptions);
  const name = resolveCurrentSite(options.site);
  await currentSite(name, target);
  printTags(name, await replaceTags(name, parseTags(values), target));
}

export async function listTags(cliOptions: CliOptions = {}): Promise<void> {
  const sites = await listTaggedSites(announcedTarget(cliOptions));
  const counts = new Map<string, number>();
  for (const tag of sites.flatMap((site) => site.tags)) {
    counts.set(tag, (counts.get(tag) ?? 0) + 1);
  }
  if (counts.size === 0) {
    console.log("No tags yet. Add one with 'buzz tags add <tag>'");
    return;
  }
  const rows = [...counts].sort(([tagA, countA], [tagB, countB]) =>
    countB - countA || tagA.localeCompare(tagB)
  );
  const width = Math.max(4, ...rows.map(([tag]) => tag.length)) + 2;
  console.log(`${"TAG".padEnd(width)}SITES`);
  for (const [tag, count] of rows) console.log(`${tag.padEnd(width)}${count}`);
}

const SITE_OPTION = "Site name (defaults to the current CNAME)";
const TAGS_ARGUMENT = "Tags, separated by spaces or commas";

export function registerTagsCommand(program: Command): void {
  const tags = program
    .command("tags")
    .description("Show or change the tags that group your sites");
  // Show is a default subcommand rather than an action on `tags` itself:
  // an option declared on the parent shadows the same option on every
  // subcommand, so `tags add x --site y` would lose its site.
  tags
    .command("show", { isDefault: true })
    .description("Show this site's tags (default)")
    .option("--site <site>", SITE_OPTION)
    .action((options: SiteOption) => showTags(options, program.opts()));
  tags
    .command("add")
    .description("Add tags to a site")
    .argument("<tags...>", TAGS_ARGUMENT)
    .option("--site <site>", SITE_OPTION)
    .action((values: string[], options: SiteOption) => addTags(values, options, program.opts()));
  tags
    .command("remove")
    .description("Remove tags from a site")
    .argument("<tags...>", TAGS_ARGUMENT)
    .option("--site <site>", SITE_OPTION)
    .action((values: string[], options: SiteOption) => removeTags(values, options, program.opts()));
  tags
    .command("set")
    .description("Replace all of a site's tags. With no tags, clear them")
    .argument("[tags...]", TAGS_ARGUMENT)
    .option("--site <site>", SITE_OPTION)
    .action((values: string[], options: SiteOption) => setTags(values, options, program.opts()));
  tags
    .command("list")
    .description("List every tag you use and how many sites have it")
    .action(() => listTags(program.opts()));
}
