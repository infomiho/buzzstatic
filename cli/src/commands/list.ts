import { Command } from "commander";
import { isSiteArray, requestJson, type CliOptions } from "../client.js";
import { announcedTarget } from "../target.js";
import { formatSize } from "../lib.js";
import { parseTags, requireTagSupport } from "./tags.js";

interface ListOptions {
  tag?: string[];
}

export async function list(cliOptions: CliOptions = {}, options: ListOptions = {}) {
  const target = announcedTarget(cliOptions);
  const sites = await requestJson(
    "/sites",
    { guard: isSiteArray, invalid: "Server returned an invalid site response" },
    {},
    { target }
  );

  const filter = parseTags(options.tag ?? []);
  const shown = filter.length
    ? requireTagSupport(sites).filter((site) => filter.every((tag) => site.tags.includes(tag)))
    : sites;
  const description = `tagged ${filter.join(" and ")}`;

  if (sites.length === 0) {
    console.log("No sites deployed");
    return;
  }
  if (shown.length === 0) {
    console.log(`No sites ${description}`);
    return;
  }

  console.log(
    `${"NAME".padEnd(24)} ${"LAST DEPLOYED".padEnd(20)} ${"SIZE".padEnd(10)} ${"VISIBILITY".padEnd(10)} TAGS`
  );
  for (const site of shown) {
    const lastDeployed = (site.last_deployed_at ?? site.created!).slice(0, 19).replace("T", " ");
    const visibility = site.private ? "private" : "public";
    const tags = (site.tags ?? []).join(", ");
    console.log(
      `${site.name.padEnd(24)} ${lastDeployed.padEnd(20)} ${formatSize(site.size_bytes).padEnd(10)} ${visibility.padEnd(10)} ${tags}`.trimEnd()
    );
  }
  if (filter.length) console.log(`\n${shown.length} of ${sites.length} sites ${description}`);
}

function collect(value: string, previous: string[]): string[] {
  return [...previous, value];
}

export function registerListCommand(program: Command) {
  program
    .command("list")
    .description("List sites owned by the signed-in user")
    .option("--tag <tag>", "Only list sites with this tag. Repeat to narrow further", collect, [])
    .action((options: ListOptions) => list(program.opts(), options));
}
