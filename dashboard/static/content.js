let page = 1;
const limit = 30;
const state = {
  filters: {
    publisher: 'All',
    final_industry: 'All',
    platform: 'All',
    display_format: 'All',
    sponsor_view: 'individual'
  }
};

function escapeHtml(str) {
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

function formatCompactNumber(num) {
  if (num === null || num === undefined) return '';
  const n = Number(num);
  if (isNaN(n)) return String(num);
  if (n >= 1000000) return (n / 1000000).toFixed(1).replace(/\.0$/, '') + 'M';
  if (n >= 1000) return (n / 1000).toFixed(1).replace(/\.0$/, '') + 'K';
  return n.toLocaleString();
}

document.addEventListener('DOMContentLoaded', () => {
  // Read URL search parameters on page load
  const urlParams = new URLSearchParams(window.location.search);
  if (urlParams.has('start_date')) state.filters.start_date = urlParams.get('start_date');
  if (urlParams.has('end_date')) state.filters.end_date = urlParams.get('end_date');
  if (urlParams.has('publisher')) state.filters.publisher = urlParams.get('publisher');
  if (urlParams.has('industry')) state.filters.final_industry = urlParams.get('industry');
  if (urlParams.has('platform')) state.filters.platform = urlParams.get('platform');
  if (urlParams.has('display_format')) state.filters.display_format = urlParams.get('display_format');
  if (urlParams.has('sponsor_view')) state.filters.sponsor_view = urlParams.get('sponsor_view') === 'parent_groups' ? 'parent_groups' : 'individual';
  if (urlParams.has('company')) state.filters.company = urlParams.get('company');
  if (urlParams.has('search')) state.filters.search = urlParams.get('search');

  const svSel = document.getElementById('exp-sponsor-view');
  if (svSel) svSel.value = state.filters.sponsor_view;

  // Initialize BIM Unified Custom Dropdowns
  if (window.BimDropdown) {
    BimDropdown.init('exp-publisher');
    BimDropdown.init('exp-industry', { searchable: true, searchPlaceholder: 'Search industry...' });
    BimDropdown.init('exp-platform');
    BimDropdown.init('exp-format');
    if (svSel) BimDropdown.init('exp-sponsor-view');
  }

  const kwInput = document.getElementById('search-keyword');
  let searchDebounceTimer = null;
  if (kwInput) {
    if (state.filters.company) {
      kwInput.value = state.filters.company;
    } else if (state.filters.search) {
      kwInput.value = state.filters.search;
    }
    kwInput.addEventListener('input', (e) => {
      const val = e.target.value.trim();
      clearTimeout(searchDebounceTimer);
      searchDebounceTimer = setTimeout(() => {
        if (val) {
          if (state.filters.company) {
            state.filters.company = val;
          } else {
            state.filters.search = val;
          }
        } else {
          delete state.filters.company;
          delete state.filters.search;
        }
        page = 1;
        updateActiveFilterBanner();
        loadContentTable();
      }, 300);
    });
  }

  fetchFilterOptions();
  updateActiveFilterBanner();
  loadContentTable();

  document.getElementById('exp-publisher').addEventListener('change', (e) => {
    state.filters.publisher = e.target.value;
    page = 1;
    updateActiveFilterBanner();
    loadContentTable();
  });

  document.getElementById('exp-industry').addEventListener('change', (e) => {
    state.filters.final_industry = e.target.value;
    page = 1;
    updateActiveFilterBanner();
    loadContentTable();
  });

  document.getElementById('exp-platform').addEventListener('change', (e) => {
    state.filters.platform = e.target.value;
    page = 1;
    updateActiveFilterBanner();
    loadContentTable();
  });

  const expFormat = document.getElementById('exp-format');
  if (expFormat) {
    expFormat.addEventListener('change', (e) => {
      state.filters.display_format = e.target.value;
      page = 1;
      updateActiveFilterBanner();
      loadContentTable();
    });
  }

  const expSponsorView = document.getElementById('exp-sponsor-view');
  if (expSponsorView) {
    expSponsorView.addEventListener('change', (e) => {
      state.filters.sponsor_view = e.target.value === 'parent_groups' ? 'parent_groups' : 'individual';
      page = 1;
      updateActiveFilterBanner();
      loadContentTable();
    });
  }

  document.getElementById('exp-reset-btn').addEventListener('click', () => {
    state.filters = { publisher: 'All', final_industry: 'All', platform: 'All', display_format: 'All', sponsor_view: 'individual' };
    document.getElementById('exp-publisher').value = 'All';
    document.getElementById('exp-industry').value = 'All';
    document.getElementById('exp-platform').value = 'All';
    if (expFormat) expFormat.value = 'All';
    if (expSponsorView) expSponsorView.value = 'individual';
    if (kwInput) kwInput.value = '';
    page = 1;
    if (window.BimDropdown) {
      BimDropdown.sync('exp-publisher');
      BimDropdown.sync('exp-industry');
      BimDropdown.sync('exp-platform');
      if (expFormat) BimDropdown.sync('exp-format');
      if (expSponsorView) BimDropdown.sync('exp-sponsor-view');
    }
    updateActiveFilterBanner();
    loadContentTable();
  });

  document.getElementById('prev-page-btn').addEventListener('click', () => {
    if (page > 1) {
      page--;
      loadContentTable();
    }
  });

  document.getElementById('next-page-btn').addEventListener('click', () => {
    const totalPages = Math.ceil((window.lastTotalRecords || 0) / limit) || 1;
    if (page < totalPages) {
      page++;
      loadContentTable();
    }
  });
});

function updateActiveFilterBanner() {
  const banner = document.getElementById('active-filter-banner');
  if (!banner) return;

  const chips = [];
  if (state.filters.company) {
    chips.push(`<strong>Company:</strong> ${state.filters.company}`);
  }
  if (state.filters.publisher && state.filters.publisher !== 'All') {
    chips.push(`<strong>Publisher:</strong> ${state.filters.publisher}`);
  }
  if (state.filters.final_industry && state.filters.final_industry !== 'All') {
    chips.push(`<strong>Industry:</strong> ${state.filters.final_industry}`);
  }
  if (state.filters.platform && state.filters.platform !== 'All') {
    chips.push(`<strong>Platform:</strong> ${state.filters.platform}`);
  }
  if (state.filters.display_format && state.filters.display_format !== 'All') {
    chips.push(`<strong>Format:</strong> ${state.filters.display_format}`);
  }
  if (state.filters.start_date && state.filters.end_date) {
    chips.push(`<strong>Period:</strong> ${escapeHtml(state.filters.start_date)} to ${escapeHtml(state.filters.end_date)}`);
  }
  if (state.filters.sponsor_view === 'parent_groups') {
    chips.push(`<strong>Sponsor View:</strong> Parent Groups`);
  }

  if (chips.length > 0) {
    banner.innerHTML = `<div style="font-size:12px; color:#344054; background:#F2F4F7; padding:8px 12px; border-radius:6px; display:inline-flex; gap:12px; align-items:center;">Active Context: ${chips.join(' | ')}</div>`;
  } else {
    banner.innerHTML = '';
  }
}

async function fetchFilterOptions() {
  try {
    const res = await fetch('/api/filters');
    const data = await res.json();
    populateSelect('exp-publisher', data.publishers || [], state.filters.publisher);
    populateSelect('exp-industry', data.industries || [], state.filters.final_industry);
    populateSelect('exp-platform', data.platforms || ['Website', 'Facebook', 'Instagram', 'Telegram'], state.filters.platform);
    populateSelect('exp-format', data.formats || ['Article', 'Video', 'Image', 'Carousel', 'Post'], state.filters.display_format);
  } catch (err) {
    console.error(err);
  }
}

function populateSelect(id, list, selectedValue = 'All') {
  const sel = document.getElementById(id);
  if (!sel) return;
  sel.innerHTML = '<option value="All">All</option>';
  list.forEach(item => {
    const opt = document.createElement('option');
    opt.value = item;
    opt.textContent = item;
    if (selectedValue && selectedValue.toLowerCase() === item.toLowerCase()) {
      opt.selected = true;
    }
    sel.appendChild(opt);
  });
  if (window.BimDropdown) {
    BimDropdown.sync(id);
  }
}

async function loadContentTable() {
  const tbody = document.getElementById('table-body');
  tbody.innerHTML = '<tr><td colspan="10" style="text-align:center; padding:30px;">Loading from BigQuery...</td></tr>';

  try {
    const res = await fetch('/api/dashboard/content', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filters: state.filters, page: page, limit: limit })
    });
    const data = await res.json();

    const totalCount = data.total ?? data.total_records ?? 0;
    window.lastTotalRecords = totalCount;
    const totalPages = Math.ceil(totalCount / limit) || 1;

    document.getElementById('record-count-text').textContent = totalCount.toLocaleString();
    document.getElementById('page-num-text').textContent = `Page ${page} of ${totalPages}`;

    const prevBtn = document.getElementById('prev-page-btn');
    const nextBtn = document.getElementById('next-page-btn');
    if (prevBtn) {
      prevBtn.disabled = (page <= 1);
      prevBtn.style.opacity = (page <= 1) ? '0.5' : '1';
      prevBtn.style.cursor = (page <= 1) ? 'not-allowed' : 'pointer';
    }
    if (nextBtn) {
      nextBtn.disabled = (page >= totalPages);
      nextBtn.style.opacity = (page >= totalPages) ? '0.5' : '1';
      nextBtn.style.cursor = (page >= totalPages) ? 'not-allowed' : 'pointer';
    }

    tbody.innerHTML = '';
    if (!data.items || data.items.length === 0) {
      tbody.innerHTML = '<tr><td colspan="10" style="text-align:center; padding:30px;">No matching records found</td></tr>';
      return;
    }

    data.items.forEach(item => {
      const tr = document.createElement('tr');
      const activeDaysHtml = (item.active_days !== null && item.active_days !== undefined) 
        ? `<span style="color:#FF6600; font-weight:700;">${item.active_days}d</span>` 
        : `<span style="color:#98A2B3;">—</span>`;

      const isGroupView = state.filters.sponsor_view === 'parent_groups';
      let sponsorSubNote = '';
      const parentList = Array.isArray(item.parent_sponsors) && item.parent_sponsors.length > 0
        ? item.parent_sponsors
        : (item.parent_sponsor ? [item.parent_sponsor] : []);
      if (isGroupView && item.individual_company && item.individual_company !== item.company) {
        sponsorSubNote = `<div class="hierarchy-row-sub">Member: ${escapeHtml(item.individual_company)}</div>`;
      } else if (parentList.length > 0) {
        const filteredParents = parentList.filter(p => p && p !== item.company);
        if (filteredParents.length > 0) {
          sponsorSubNote = `<div class="hierarchy-row-sub">Parent${filteredParents.length > 1 ? 's' : ''}: ${escapeHtml(filteredParents.join(', '))}</div>`;
        }
      }

      // Telegram Engagement
      let engHtml = '<span class="tg-no-engagement">—</span>';
      if (item.telegram_engagement) {
        const te = item.telegram_engagement;
        const vStr = (te.views !== null && te.views !== undefined) ? `👁 ${formatCompactNumber(te.views)}` : null;
        const rStr = (te.reactions_count !== null && te.reactions_count !== undefined) ? `❤️ ${formatCompactNumber(te.reactions_count)}` : null;
        let tooltip = '';
        if (te.top_reactions && typeof te.top_reactions === 'object') {
          tooltip = Object.entries(te.top_reactions).map(([emoji, cnt]) => `${emoji} ${cnt}`).join('  ');
        }
        if (vStr || rStr) {
          engHtml = `
            <span class="tg-engagement-pill" title="${escapeHtml(tooltip || 'Telegram Engagement')}">
              ${vStr ? `<span class="tg-stat tg-views">${vStr}</span>` : ''}
              ${rStr ? `<span class="tg-stat tg-reactions">${rStr}</span>` : ''}
            </span>
          `;
        }
      }

      const relCount = Array.isArray(item.related_content) ? item.related_content.length : 0;
      const relBadge = relCount > 0 
        ? `<span class="kpi-delta positive" style="font-size:10px; margin-left:4px; padding:1px 5px; font-weight:700;" title="${relCount} linked cross-platform post(s)">🔗 ${relCount}</span>` 
        : '';

      tr.innerHTML = `
        <td style="font-weight:700;">${escapeHtml(item.company)}${sponsorSubNote}</td>
        <td>${escapeHtml(item.industry)}</td>
        <td>${escapeHtml(item.publisher)}</td>
        <td>${(item.platforms && item.platforms.length > 0 ? item.platforms : [item.platform || 'Website']).map(p => `<span class="kpi-delta neutral" style="font-size:11px; margin-right:2px;">${escapeHtml(p)}</span>`).join('')}</td>
        <td>${escapeHtml(item.format)}</td>
        <td>${escapeHtml(item.published_date)}</td>
        <td>${activeDaysHtml}</td>
        <td>${engHtml}</td>
        <td style="max-width:300px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;" title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</td>
        <td>
          <div class="ce-action-group">
            ${item.content_url && item.content_url !== '#' ? `<a href="${escapeHtml(item.content_url)}" target="_blank" rel="noopener noreferrer" class="link-btn" style="display:inline-flex; align-items:center; gap:4px;">View Article <i data-lucide="external-link" style="width:12px;height:12px;"></i></a>` : '<span style="color:#98A2B3;">N/A</span>'}
          </div>
        </td>
      `;
      tbody.appendChild(tr);
    });
    if (window.lucide) lucide.createIcons();

  } catch (err) {
    console.error(err);
    tbody.innerHTML = '<tr><td colspan="10" style="text-align:center; color:red; padding:30px;">Failed to load records from BigQuery</td></tr>';
  }
}

function closeLinkedContentDrawer() {
  const backdrop = document.getElementById('ce-linked-backdrop');
  const drawer = document.getElementById('ce-linked-drawer');
  if (backdrop) {
    backdrop.classList.remove('open');
    backdrop.setAttribute('aria-hidden', 'true');
  }
  if (drawer) {
    drawer.classList.remove('open');
    drawer.setAttribute('aria-hidden', 'true');
  }
}

async function openLinkedContentDrawer(recordId) {
  const backdrop = document.getElementById('ce-linked-backdrop');
  const drawer = document.getElementById('ce-linked-drawer');
  const titleEl = document.getElementById('ce-linked-title');
  const subEl = document.getElementById('ce-linked-sub');
  const bodyEl = document.getElementById('ce-linked-body');
  if (!drawer || !bodyEl) return;

  if (backdrop) {
    backdrop.classList.add('open');
    backdrop.setAttribute('aria-hidden', 'false');
  }
  drawer.classList.add('open');
  drawer.setAttribute('aria-hidden', 'false');
  if (titleEl) titleEl.textContent = `Content Details · ${recordId}`;
  if (subEl) subEl.textContent = 'Cross-platform discovery retired';
  bodyEl.innerHTML = '<div class="ce-linked-meta">Historical Huginn discovery and cross-platform URL connector have been retired in BIM V3.0.</div>';
}

document.addEventListener('DOMContentLoaded', () => {
  const closeBtn = document.getElementById('ce-linked-close');
  const backdrop = document.getElementById('ce-linked-backdrop');
  if (closeBtn) closeBtn.addEventListener('click', closeLinkedContentDrawer);
  if (backdrop) backdrop.addEventListener('click', closeLinkedContentDrawer);

  fetch('/api/review/summary')
    .then(r => r.ok ? r.json() : null)
    .then(data => {
      if (!data) return;
      const count = data.left_to_review?.count ?? data.total_pending ?? 0;
      const badge = document.getElementById('main-nav-review-badge');
      if (badge) badge.textContent = String(count);
    })
    .catch(() => {});
});
