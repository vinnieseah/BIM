let page = 1;
const limit = 30;
const state = {
  filters: {
    publisher: 'All',
    final_industry: 'All',
    platform: 'All',
    display_format: 'All'
  }
};

document.addEventListener('DOMContentLoaded', () => {
  // Read URL search parameters on page load
  const urlParams = new URLSearchParams(window.location.search);
  if (urlParams.has('start_date')) state.filters.start_date = urlParams.get('start_date');
  if (urlParams.has('end_date')) state.filters.end_date = urlParams.get('end_date');
  if (urlParams.has('publisher')) state.filters.publisher = urlParams.get('publisher');
  if (urlParams.has('industry')) state.filters.final_industry = urlParams.get('industry');
  if (urlParams.has('platform')) state.filters.platform = urlParams.get('platform');
  if (urlParams.has('display_format')) state.filters.display_format = urlParams.get('display_format');
  if (urlParams.has('company')) state.filters.company = urlParams.get('company');
  if (urlParams.has('search')) state.filters.search = urlParams.get('search');

  // Initialize BIM Unified Custom Dropdowns
  if (window.BimDropdown) {
    BimDropdown.init('exp-publisher');
    BimDropdown.init('exp-industry', { searchable: true, searchPlaceholder: 'Search industry...' });
    BimDropdown.init('exp-platform');
    BimDropdown.init('exp-format');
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

  document.getElementById('exp-reset-btn').addEventListener('click', () => {
    state.filters = { publisher: 'All', final_industry: 'All', platform: 'All', display_format: 'All' };
    document.getElementById('exp-publisher').value = 'All';
    document.getElementById('exp-industry').value = 'All';
    document.getElementById('exp-platform').value = 'All';
    if (expFormat) expFormat.value = 'All';
    if (kwInput) kwInput.value = '';
    page = 1;
    if (window.BimDropdown) {
      BimDropdown.sync('exp-publisher');
      BimDropdown.sync('exp-industry');
      BimDropdown.sync('exp-platform');
      if (expFormat) BimDropdown.sync('exp-format');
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
    chips.push(`<strong>Period:</strong> ${state.filters.start_date} to ${state.filters.end_date}`);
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
  tbody.innerHTML = '<tr><td colspan="9" style="text-align:center; padding:30px;">Loading from BigQuery...</td></tr>';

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
      tbody.innerHTML = '<tr><td colspan="9" style="text-align:center; padding:30px;">No matching records found</td></tr>';
      return;
    }

    data.items.forEach(item => {
      const tr = document.createElement('tr');
      const activeDaysHtml = (item.active_days !== null && item.active_days !== undefined) 
        ? `<span style="color:#FF5A00; font-weight:700;">${item.active_days}d</span>` 
        : `<span style="color:#98A2B3;">—</span>`;

      tr.innerHTML = `
        <td style="font-weight:700;">${item.company}</td>
        <td>${item.industry}</td>
        <td>${item.publisher}</td>
        <td>${(item.platforms && item.platforms.length > 0 ? item.platforms : [item.platform || 'Website']).map(p => `<span class="kpi-delta neutral" style="font-size:11px; margin-right:2px;">${p}</span>`).join('')}</td>
        <td>${item.format}</td>
        <td>${item.published_date}</td>
        <td>${activeDaysHtml}</td>
        <td style="max-width:300px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;" title="${item.title}">${item.title}</td>
        <td>
          ${item.content_url && item.content_url !== '#' ? `<a href="${item.content_url}" target="_blank" class="link-btn">View Article ↗</a>` : '<span style="color:#98A2B3;">N/A</span>'}
        </td>
      `;
      tbody.appendChild(tr);
    });

  } catch (err) {
    console.error(err);
    tbody.innerHTML = '<tr><td colspan="9" style="text-align:center; color:red; padding:30px;">Failed to load records from BigQuery</td></tr>';
  }
}
