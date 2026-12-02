---
title: Organize Sites With Tags
description: Group related sites with tags and find them on the dashboard.
sidebar:
  order: 8
---

Tags group related sites, for example every site for one client or every preview. A tag belongs to the site, so it stays across deployments and goes away when the site is deleted. Only the site owner sees tags. Visitors never do.

## Tag A Site

Run this from a project containing its Buzz `CNAME` file, or pass `--site <name>`:

```bash
buzz tags add client acme
buzz tags remove acme
buzz tags
```

`buzz tags` prints the site's tags. `buzz tags set` replaces all of them, and `buzz tags set` with no tags clears them.

In the dashboard, open the site and select **Add tags** in its **Tags** section. Type a tag and press Enter, or pick one you already use from the suggestions. Changes save as you go.

Tags use lowercase letters, numbers and dashes, up to 32 characters. Buzz lowercases what you type and drops a leading `#`, so `#Docs` becomes `docs`. A site can have up to 10 tags.

A deployment token can update a site's files but cannot change its tags.

## Find Sites By Tag

```bash
buzz list --tag client
buzz tags list
```

Repeat `--tag` to list only sites that have all the given tags. `buzz tags list` shows every tag you use and how many sites have it.

The dashboard shows each site's tags under its name. Select a tag to show only the sites that have it.

You can also type in the search above the site list. Start with `#` to pick a tag, and type anything else to match site names. Each tag you add narrows the list to sites that have all of them. Tags are part of the page address, so you can bookmark or share a filtered list.
