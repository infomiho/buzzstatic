import { TagInput } from './tag-input.js';

// A leading # (or tag:) makes the search a tag. Other text matches site names.
const TAG_QUERY = /^(#|tag:)/;
const SUGGESTION_LIMIT = 5;

function siteCount(count) {
    return `${count} site${count === 1 ? '' : 's'}`;
}

/**
 * The dashboard's site search: tags narrow the list (every tag must match)
 * and plain text matches site names. Tags live in the URL as ?tag=, so a
 * filtered view can be shared and survives a reload.
 */
export class SiteSearch {
    constructor(host, onChange) {
        this.onChange = onChange;
        this.tags = new URLSearchParams(location.search).getAll('tag');
        this.text = '';
        this.tagCounts = new Map();
        this.input = new TagInput({
            label: 'Search sites',
            placeholder: 'Search sites or #tag',
            addsTypedText: false,
            getTags: () => this.tags,
            suggest: query => this.suggest(query),
            onAdd: tag => {
                this.setTags([...this.tags, tag]);
                return null;
            },
            onRemove: tag => this.setTags(this.tags.filter(existing => existing !== tag)),
            onInput: text => {
                this.text = TAG_QUERY.test(text) ? '' : text.trim().toLowerCase();
                this.onChange();
            },
        });
        host.append(this.input.element);
    }

    setSites(sites) {
        this.tagCounts = new Map();
        for (const site of sites) {
            for (const tag of site.tags) this.tagCounts.set(tag, (this.tagCounts.get(tag) || 0) + 1);
        }
    }

    suggest(query) {
        if (!TAG_QUERY.test(query)) return [];
        const needle = query.replace(TAG_QUERY, '').trim().toLowerCase();
        return [...this.tagCounts]
            .filter(([tag]) => !this.tags.includes(tag) && tag.includes(needle))
            .sort(([tagA, countA], [tagB, countB]) => countB - countA || tagA.localeCompare(tagB))
            .slice(0, SUGGESTION_LIMIT)
            .map(([tag, count]) => ({ value: tag, meta: siteCount(count) }));
    }

    matches(site) {
        return this.tags.every(tag => site.tags.includes(tag)) && site.name.includes(this.text);
    }

    get active() {
        return Boolean(this.tags.length || this.text);
    }

    /** "tagged docs and client and matching “blog”", or '' without a search. */
    describe() {
        const parts = [];
        if (this.tags.length) parts.push(`tagged ${this.tags.join(' and ')}`);
        if (this.text) parts.push(`matching “${this.text}”`);
        return parts.join(' and ');
    }

    toggleTag(tag) {
        const tags = this.tags.includes(tag) ? this.tags.filter(existing => existing !== tag) : [...this.tags, tag];
        this.setTags(tags);
        this.input.refresh();
    }

    clear() {
        this.tags = [];
        this.writeTagsToUrl();
        this.input.clear();
        this.input.focus();
    }

    setTags(tags) {
        this.tags = tags;
        this.writeTagsToUrl();
        this.onChange();
    }

    writeTagsToUrl() {
        const params = new URLSearchParams(location.search);
        params.delete('tag');
        for (const tag of this.tags) params.append('tag', tag);
        const query = params.toString();
        history.replaceState(null, '', query ? `?${query}` : location.pathname);
    }
}
