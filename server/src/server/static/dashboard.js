import { runAction } from './actions.js';
import { openDeployDialog } from './deploy.js';
import { formatSize, timeAgo } from './format.js';
import { request } from './http.js';
import { SiteSearch } from './site-search.js';

const DOMAIN = document.getElementById('dashboard-root').dataset.domain;

function esc(str) {
    const element = document.createElement('div');
    element.textContent = str;
    return element.innerHTML;
}

function siteUrl(name) {
    if (DOMAIN && DOMAIN !== 'localhost:8080') return 'https://' + name + '.' + DOMAIN;
    return 'http://' + name + '.localhost:8080';
}

function emptyState(title, description, ctaHtml) {
    return `<div class="flex flex-col items-start gap-2 px-5 py-8">
        <h3 class="text-xl font-bold">${title}</h3>
        <p class="max-w-md text-rule">${description}</p>
        ${ctaHtml || ''}
    </div>`;
}

let sites = [];
const search = document.getElementById('site-search-field')
    ? new SiteSearch(document.getElementById('site-search-field'), renderSites)
    : null;

function siteTags(site) {
    if (!site.tags.length) return '';
    const buttons = site.tags.map(tag => {
        const pressed = search.tags.includes(tag);
        return '<li><button type="button" class="tag-text" data-filter-tag="' + esc(tag) + '" data-site="' + esc(site.name) + '"'
            + ' aria-pressed="' + pressed + '" aria-label="Sites tagged ' + esc(tag) + '">'
            + '<span aria-hidden="true">#</span>' + esc(tag) + '</button></li>';
    }).join('');
    return '<ul class="site-row-tags" aria-label="Tags">' + buttons + '</ul>';
}

function sitesSummary(shownCount) {
    const description = search.describe();
    if (!description) return '<strong>' + sites.length + '</strong> sites';
    return '<strong>' + shownCount + '</strong> of ' + sites.length + ' sites ' + esc(description);
}

// Re-rendering replaces the rows, so a focused tag hands focus to its replacement.
function focusedTag() {
    const active = document.activeElement;
    if (!active?.dataset.filterTag) return null;
    return '[data-filter-tag="' + CSS.escape(active.dataset.filterTag) + '"][data-site="' + CSS.escape(active.dataset.site) + '"]';
}

function renderSites() {
    const container = document.getElementById('sites-container');
    const focusSelector = focusedTag();
    const shown = sites.filter(site => search.matches(site));
    document.getElementById('sites-summary').innerHTML = sitesSummary(shown.length);
    if (!shown.length) {
        const description = search.tags.length ? 'Try a different name or remove a tag.' : 'Try a different name.';
        container.innerHTML = emptyState(
            'No sites match this search',
            description,
            '<button type="button" class="btn-sm-ghost" id="clear-site-search">Clear search</button>',
        );
        document.getElementById('clear-site-search').addEventListener('click', () => search.clear());
        return;
    }

    let html = '<div class="overflow-x-auto"><table class="table"><thead><tr>';
    html += '<th>Name</th><th>Visibility</th><th>Last deployed</th><th>Total Views</th><th class="text-right">Actions</th>';
    html += '</tr></thead><tbody>';
    for (const site of shown) {
        const url = siteUrl(site.name);
        const name = esc(site.name);
        html += '<tr>';
        html += '<td><a href="/dashboard/sites/' + encodeURIComponent(site.name) + '" class="link">' + name + '</a>' + siteTags(site) + '</td>';
        html += '<td>' + window.visibilityBadge(Boolean(site.private)) + '</td>';
        html += '<td class="text-rule">' + timeAgo(site.last_deployed_at) + '</td>';
        html += '<td class="tabular-nums text-rule">' + (site.total_views || 0).toLocaleString() + '</td>';
        html += '<td class="text-right"><a href="' + esc(url) + '" target="_blank" class="btn-sm-outline">View live</a></td>';
        html += '</tr>';
    }
    container.innerHTML = html + '</tbody></table></div>';
    if (focusSelector) container.querySelector(focusSelector)?.focus();
}

async function loadSites() {
    const container = document.getElementById('sites-container');
    try {
        sites = await request('/sites');
        document.getElementById('stat-sites').textContent = sites.length;
        const totalBytes = sites.reduce((sum, site) => sum + (site.size_bytes || 0), 0);
        document.getElementById('stat-size').textContent = formatSize(totalBytes);
        if (!sites.length) {
            container.innerHTML = emptyState('No sites yet', 'Reload to see how to deploy one.');
            return;
        }
        search.setSites(sites);
        renderSites();
    } catch {
        container.innerHTML = emptyState('Failed to load sites', 'Something went wrong. Please refresh the page.');
    }
}

document.getElementById('sites-container')?.addEventListener('click', event => {
    const tag = event.target.closest('[data-filter-tag]');
    if (tag) search.toggleTag(tag.dataset.filterTag);
});

const deleteTokenDialog = document.getElementById('delete-token-dialog');
const closeDeleteToken = () => window.BuzzDialogs.close(deleteTokenDialog);
document.getElementById('cancel-delete-token').addEventListener('click', closeDeleteToken);
window.BuzzDialogs.onCancel(deleteTokenDialog, closeDeleteToken);

function confirmDeleteToken(tokenId) {
    const button = document.getElementById('confirm-delete-token');
    const newButton = button.cloneNode(true);
    button.parentNode.replaceChild(newButton, button);
    const error = document.getElementById('delete-token-error');
    error.classList.add('hidden');
    newButton.addEventListener('click', () => runAction(newButton, 'Revoking...', async () => {
        try {
            await request('/tokens/' + encodeURIComponent(tokenId), { method: 'DELETE' }, 'Buzz could not revoke this token.');
            window.BuzzDialogs.close(deleteTokenDialog);
            await loadTokens();
        } catch (requestError) {
            error.textContent = requestError.message;
            error.classList.remove('hidden');
        }
    }));
    window.BuzzDialogs.open(deleteTokenDialog, document.activeElement);
}

async function loadTokens() {
    const container = document.getElementById('tokens-container');
    try {
        const tokens = await request('/tokens');
        document.getElementById('stat-tokens').textContent = tokens.length;
        if (!tokens.length) {
            container.innerHTML = emptyState('No deploy tokens', 'Create tokens via the CLI for CI/CD deployments.');
            return;
        }

        let html = '<div class="overflow-x-auto"><table class="table"><thead><tr>';
        html += '<th>Name</th><th>Site</th><th>Created</th><th>Last Used</th><th class="text-right">Actions</th>';
        html += '</tr></thead><tbody>';
        for (const token of tokens) {
            html += '<tr>';
            html += '<td class="font-bold">' + esc(token.name) + '</td>';
            html += '<td><span class="badge-outline">' + esc(token.site_name) + '</span></td>';
            html += '<td class="text-rule">' + timeAgo(token.created_at) + '</td>';
            html += '<td class="text-rule">' + (token.last_used_at ? timeAgo(token.last_used_at) : 'Never') + '</td>';
            html += '<td class="text-right"><button class="btn-sm-outline border-danger text-danger-dark" data-token="' + esc(token.id) + '">Revoke</button></td>';
            html += '</tr>';
        }
        container.innerHTML = html + '</tbody></table></div>';
        container.querySelectorAll('[data-token]').forEach(button => {
            button.addEventListener('click', () => confirmDeleteToken(button.dataset.token));
        });
    } catch {
        container.innerHTML = emptyState('Failed to load tokens', 'Something went wrong. Please refresh the page.');
    }
}

window.onDeploySuccess = () => loadSites();

function initFirstRun() {
    const deployButton = document.getElementById('first-run-deploy');
    if (!deployButton) return;
    deployButton.addEventListener('click', () => openDeployDialog());
    let deployed = false;
    window.onDeploySuccess = () => { deployed = true; };
    document.getElementById('deploy-dialog').addEventListener('close', () => {
        if (deployed) location.reload();
    });
}

document.getElementById('deploy-site')?.addEventListener('click', () => openDeployDialog());
if (document.getElementById('sites-container')) {
    loadSites();
    loadTokens();
}
initFirstRun();
