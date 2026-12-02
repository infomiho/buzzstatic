import { request } from './http.js';
import { element, TagInput } from './tag-input.js';

// Mirrors server/site_tags.py so most mistakes are caught before a request.
const MAX_TAGS_PER_SITE = 10;
const TAG_PATTERN = /^[a-z0-9][a-z0-9-]{0,31}$/;
const SUGGESTION_LIMIT = 5;

function normalizeTag(raw) {
    return raw.trim().toLowerCase().replace(/^#/, '');
}

function siteCount(count) {
    return `${count} site${count === 1 ? '' : 's'}`;
}

/** The Tags section on the site details page and its edit dialog. */
export function initSiteTags(siteName) {
    const container = document.getElementById('site-tags');
    const list = container.querySelector('.site-tags-list');
    const empty = document.getElementById('site-tags-empty');
    const editButton = document.getElementById('edit-site-tags');
    const dialog = document.getElementById('site-tags-dialog');

    let savedTags = JSON.parse(container.dataset.tags);
    // While the dialog is open, new tags stay at the end so chips don't jump.
    let tags = [...savedTags];
    const usage = new Map(JSON.parse(container.dataset.tagUsage).map(entry => [entry.tag, entry.site_count]));
    let saving = Promise.resolve();

    function renderLine() {
        list.replaceChildren(...[...savedTags].sort().map(tag => {
            const link = element('a', 'tag-text');
            link.href = '/?' + new URLSearchParams({ tag });
            link.setAttribute('aria-label', `Sites tagged ${tag}`);
            const mark = element('span', '', '#');
            mark.setAttribute('aria-hidden', 'true');
            link.append(mark, tag);
            const item = element('li');
            item.append(link);
            return item;
        }));
        list.hidden = !savedTags.length;
        empty.hidden = Boolean(savedTags.length);
        editButton.textContent = savedTags.length ? 'Edit tags' : 'Add tags';
    }

    function countUsage(tag, change) {
        const count = (usage.get(tag) || 0) + change;
        if (count > 0) usage.set(tag, count);
        else usage.delete(tag);
    }

    // Saves run one after another and send the tags as they are when each runs.
    function save() {
        saving = saving.then(async () => {
            try {
                const result = await request(
                    '/sites/' + encodeURIComponent(siteName) + '/tags',
                    {
                        method: 'PUT',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ tags }),
                    },
                    'Buzz could not save the tags.',
                );
                savedTags = result.tags;
            } catch (error) {
                for (const tag of tags) countUsage(tag, -1);
                tags = [...savedTags];
                for (const tag of tags) countUsage(tag, 1);
                input.showError(error.message);
                input.refresh();
            }
            renderLine();
        });
    }

    function suggest(query, current) {
        const tag = normalizeTag(query);
        if (tag && !TAG_PATTERN.test(tag)) return [];
        const existing = [...usage]
            .filter(([candidate]) => !current.includes(candidate) && candidate.includes(tag))
            .sort(([tagA, countA], [tagB, countB]) => countB - countA || tagA.localeCompare(tagB))
            .slice(0, SUGGESTION_LIMIT)
            .map(([candidate, count]) => ({ value: candidate, meta: siteCount(count) }));
        if (tag && !current.includes(tag) && !usage.has(tag)) {
            existing.push({ value: tag, meta: 'New tag', isNew: true });
        }
        return existing;
    }

    function add(raw) {
        const tag = normalizeTag(raw);
        if (!TAG_PATTERN.test(tag)) return 'Use lowercase letters, numbers and dashes, up to 32 characters.';
        if (tags.includes(tag)) return `This site is already tagged ${tag}.`;
        if (tags.length >= MAX_TAGS_PER_SITE) return `A site can have up to ${MAX_TAGS_PER_SITE} tags.`;
        tags = [...tags, tag];
        countUsage(tag, 1);
        save();
        return null;
    }

    function remove(tag) {
        tags = tags.filter(existing => existing !== tag);
        countUsage(tag, -1);
        save();
    }

    const input = new TagInput({
        label: `Tags for ${siteName}`,
        placeholder: 'Add tag',
        hint: `Lowercase letters, numbers and dashes. Up to ${MAX_TAGS_PER_SITE} tags.`,
        getTags: () => tags,
        suggest,
        onAdd: add,
        onRemove: remove,
    });
    document.getElementById('site-tags-field').append(input.element);

    const close = () => window.BuzzDialogs.close(dialog);
    document.getElementById('close-site-tags').addEventListener('click', close);
    window.BuzzDialogs.onCancel(dialog, close);
    editButton.addEventListener('click', () => {
        tags = [...savedTags];
        input.clear();
        window.BuzzDialogs.open(dialog, editButton);
    });
}
