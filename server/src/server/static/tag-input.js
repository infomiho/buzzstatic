export function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
}

let nextInputId = 0;

/**
 * A text input holding tags as removable chips, with a list of suggestions.
 * Enter or comma adds a tag, Backspace on an empty input removes the last one,
 * arrow keys move through suggestions and Escape closes them. Suggestions open
 * on typing, a click or ArrowDown, never on focus alone. With addsTypedText
 * off, only a suggestion can become a tag and typed text stays as it is.
 */
export class TagInput {
    constructor({ label, placeholder, hint, getTags, suggest, onAdd, onRemove, onInput, addsTypedText = true }) {
        Object.assign(this, { getTags, suggest, onAdd, onRemove, onInput, addsTypedText });
        this.suggestions = [];
        this.active = 0;
        this.id = `tag-input-${nextInputId++}`;

        this.element = element('div', 'tag-input');
        this.box = element('div', 'tag-input-box');
        this.chips = element('ul', 'contents');
        this.input = element('input', 'tag-input-field');
        Object.assign(this.input, { placeholder, autocomplete: 'off', spellcheck: false });
        this.input.setAttribute('role', 'combobox');
        this.input.setAttribute('aria-label', label);
        this.input.setAttribute('aria-autocomplete', 'list');
        this.input.setAttribute('aria-expanded', 'false');
        this.input.setAttribute('aria-controls', `${this.id}-list`);
        this.list = element('ul', 'tag-suggestions');
        this.list.id = `${this.id}-list`;
        this.list.setAttribute('role', 'listbox');
        this.list.setAttribute('aria-label', 'Suggested tags');
        this.list.hidden = true;
        this.error = element('p', 'field-error');
        this.error.setAttribute('role', 'alert');
        this.error.hidden = true;

        this.box.append(this.chips, this.input);
        this.element.append(this.box, this.list);
        if (hint) this.element.append(element('p', 'field-hint', hint));
        this.element.append(this.error);
        this.bindEvents();
        this.refresh();
    }

    bindEvents() {
        this.box.addEventListener('mousedown', event => {
            if (event.target === this.box) {
                event.preventDefault();
                this.input.focus();
            }
        });
        this.chips.addEventListener('click', event => {
            const remove = event.target.closest('[data-remove-tag]');
            if (!remove) return;
            this.onRemove(remove.dataset.removeTag);
            this.refresh();
            this.input.focus();
        });
        this.list.addEventListener('mousedown', event => {
            const option = event.target.closest('[role=option]');
            if (!option) return;
            event.preventDefault();
            this.commit(option.dataset.value);
        });
        this.input.addEventListener('input', () => {
            this.active = 0;
            this.showError(null);
            this.onInput?.(this.input.value);
            this.openSuggestions();
        });
        this.input.addEventListener('click', () => this.openSuggestions());
        this.input.addEventListener('blur', () => this.closeSuggestions());
        this.input.addEventListener('keydown', event => this.onKeydown(event));
    }

    onKeydown(event) {
        const open = !this.list.hidden;
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            if (!open) return this.openSuggestions();
            const step = event.key === 'ArrowDown' ? 1 : -1;
            this.active = (this.active + step + this.suggestions.length) % this.suggestions.length;
            this.renderSuggestions();
        } else if (event.key === 'Enter' || event.key === ',') {
            const typed = this.addsTypedText ? this.input.value : '';
            const value = open ? this.suggestions[this.active].value : typed;
            if (!value.trim()) return;
            event.preventDefault();
            this.commit(value);
        } else if (event.key === 'Backspace' && !this.input.value) {
            const tags = this.getTags();
            if (!tags.length) return;
            this.onRemove(tags[tags.length - 1]);
            this.refresh();
        } else if (event.key === 'Escape' && open) {
            // Close the list without closing the dialog around it.
            event.preventDefault();
            event.stopPropagation();
            this.closeSuggestions();
        }
    }

    commit(value) {
        const error = this.onAdd(value);
        this.showError(error);
        if (!error) {
            this.input.value = '';
            this.onInput?.('');
        }
        this.active = 0;
        this.refresh();
        this.input.focus();
    }

    clear() {
        this.input.value = '';
        this.onInput?.('');
        this.showError(null);
        this.refresh();
    }

    showError(message) {
        this.error.hidden = !message;
        this.error.textContent = message || '';
    }

    refresh() {
        this.chips.replaceChildren(...this.getTags().map(tag => {
            const chip = element('li', 'tag-chip', `#${tag}`);
            const remove = element('button', 'tag-chip-remove', '×');
            remove.type = 'button';
            remove.dataset.removeTag = tag;
            remove.setAttribute('aria-label', `Remove ${tag}`);
            chip.append(remove);
            return chip;
        }));
        if (!this.list.hidden) this.openSuggestions();
    }

    openSuggestions() {
        this.suggestions = this.suggest(this.input.value, this.getTags());
        if (!this.suggestions.length) return this.closeSuggestions();
        this.active = Math.min(this.active, this.suggestions.length - 1);
        this.renderSuggestions();
    }

    renderSuggestions() {
        this.list.replaceChildren(...this.suggestions.map((suggestion, index) => {
            const option = element('li', 'tag-suggestion');
            option.id = `${this.id}-option-${index}`;
            option.dataset.value = suggestion.value;
            option.setAttribute('role', 'option');
            option.setAttribute('aria-selected', String(index === this.active));
            const label = element('span', '', `#${suggestion.value}`);
            if (suggestion.isNew) label.prepend(element('span', 'font-normal', 'Create '));
            option.append(label, element('span', 'tag-suggestion-meta', suggestion.meta));
            return option;
        }));
        this.list.hidden = false;
        this.input.setAttribute('aria-expanded', 'true');
        this.input.setAttribute('aria-activedescendant', `${this.id}-option-${this.active}`);
    }

    focus() {
        this.input.focus();
    }

    closeSuggestions() {
        this.list.hidden = true;
        this.input.setAttribute('aria-expanded', 'false');
        this.input.removeAttribute('aria-activedescendant');
    }
}
