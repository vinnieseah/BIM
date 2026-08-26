// Global Application State
const state = {
  filters: {
    start_date: '2026-07-27',
    end_date: '2026-08-23',
    publisher: 'All',
    final_industry: 'All',
    platform: 'All',
    display_format: 'All'
  },
  selectedPublisher: 'The Straits Times',
  selectedIndustry: 'Financial Services (Banking, Insurance, FinTech)',
  activeSpotlightCompany: null,
  trendChart: null,
  latestCompleteSunday: '2026-08-23'
};

// Utility: HTML Escaping
function escapeHtml(str) {
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

// Reusable Publisher Logo Helper
function getPublisherLogo(name) {
  if (!name) return null;
  const n = name.toLowerCase().trim();
  if (n.includes('straits')) return '/static/logos/st.svg';
  if (n.includes('cna') || n.includes('channel newsasia')) return '/static/logos/cna.svg';
  if (n.includes('business times')) return '/static/logos/bt.svg';
  if (n.includes('mothership')) return '/static/logos/mothership.svg';
  if (n.includes('asiaone')) return '/static/logos/asiaone.svg';
  if (n.includes('rice')) return '/static/logos/rice.svg';
  if (n.includes('msn') || n.includes('mustshare')) return '/static/logos/msn.svg';
  if (n.includes('8days') || n.includes('eight days') || n.includes('8 days')) return '/static/logos/8days.svg';
  if (n.includes('vulcan')) return '/static/logos/vulcan.svg';
  return null;
}

// Publisher Short Code Helper for Heatmaps
function getPublisherShortCode(name) {
  if (!name) return '';
  const n = name.toLowerCase().trim();
  if (n.includes('straits')) return 'ST';
  if (n.includes('cna') || n.includes('channel newsasia')) return 'CNA';
  if (n.includes('business times')) return 'BT';
  if (n.includes('mothership')) return 'Mothership';
  if (n.includes('asiaone')) return 'AsiaOne';
  if (n.includes('rice')) return 'RICE';
  if (n.includes('msn') || n.includes('mustshare')) return 'MSN';
  if (n.includes('8days') || n.includes('eight days') || n.includes('8 days')) return '8days';
  if (n.includes('vulcan')) return 'Vulcan';
  return name.length > 8 ? name.substring(0, 8) + '...' : name;
}

// Industry Short Name Helper for Heatmaps
function getIndustryShortCode(name) {
  if (!name) return '';
  const n = name.trim();
  if (n.includes('Financial Services') || n.includes('Banking') || n.includes('BFI')) return 'Financial Services';
  if (n.includes('Consumer Electronics')) return 'Consumer Electronics';
  if (n.includes('Technology & Telecommunications')) return 'Tech & Telco';
  if (n.includes('Professional & Business Services')) return 'Prof Services';
  if (n.includes('Retail & E-Commerce')) return 'Retail & E-Com';
  if (n.includes('Travel, Tourism & Hospitality')) return 'Travel & Tourism';
  if (n.includes('Government & Public Sector')) return 'Govt & Public';
  if (n.includes('Property & Real Estate (Commercial / Mixed)')) return 'Commercial Property';
  if (n.includes('Property & Real Estate (Retail)')) return 'Retail Property';
  if (n.includes('Automotive')) return 'Automotive';
  if (n.includes('Healthcare & Wellness')) return 'Healthcare';
  if (n.includes('Beauty & Personal Care')) return 'Beauty';
  if (n.includes('Food & Beverage')) return 'F&B';
  if (n.includes('FMCG')) return 'FMCG';
  if (n.includes('Fashion, Luxury & Lifestyle')) return 'Fashion & Luxury';
  if (n.includes('Education & Training')) return 'Education';
  if (n.includes('Energy, Utilities & Fuels')) return 'Energy & Utilities';
  if (n.includes('Entertainment, Media & Gaming')) return 'Entertainment';
  if (n.includes('HR, Recruitment & Staffing')) return 'HR & Staffing';
  if (n.includes('Industrial & Manufacturing')) return 'Manufacturing';
  if (n.includes('Non-Profit, Associations & NGOs')) return 'Non-Profit & NGOs';
  if (n.includes('Aviation & Transportation')) return 'Aviation & Transport';
  return n.length > 15 ? n.substring(0, 15) + '...' : n;
}

// Format numbers with commas
function formatNumber(num) {
  if (num === null || num === undefined) return '0';
  return num.toLocaleString();
}

// Format display count for Sponsored Content & Sponsored Packages
// Values round DOWN to nearest 10 if >= 10, displaying a "+"
function formatHeadlinePlusVal(val) {
  if (val === null || val === undefined || isNaN(val) || val === 0) return '0';
  if (val < 10) return `${val}`;
  const rounded = Math.floor(val / 10) * 10;
  return `${rounded}+`;
}

// Helper: parse local date string YYYY-MM-DD
function parseLocalDate(dateStr) {
  const parts = dateStr.split('-');
  return new Date(parseInt(parts[0], 10), parseInt(parts[1], 10) - 1, parseInt(parts[2], 10));
}

// Helper: format Date object to YYYY-MM-DD
function formatDateISO(d) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

// Helper: format Monday week start into full weekly range label e.g. '27 Jul – 02 Aug', '03 – 09 Aug'
function formatWeekRangeLabel(weekStartStr) {
  if (!weekStartStr) return '';
  const ws = parseLocalDate(weekStartStr);
  const we = new Date(ws);
  we.setDate(ws.getDate() + 6);

  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const wsDay = String(ws.getDate()).padStart(2, '0');
  const weDay = String(we.getDate()).padStart(2, '0');
  const wsMonth = months[ws.getMonth()];
  const weMonth = months[we.getMonth()];
  const wsYear = ws.getFullYear();
  const weYear = we.getFullYear();

  if (wsMonth === weMonth && wsYear === weYear) {
    return `${wsDay} \u2013 ${weDay} ${weMonth}`;
  } else if (wsYear === weYear) {
    return `${wsDay} ${wsMonth} \u2013 ${weDay} ${weMonth}`;
  } else {
    return `${wsDay} ${wsMonth} ${wsYear} \u2013 ${weDay} ${weMonth} ${weYear}`;
  }
}

// Date Bounds Calculation Helper
function getDateBounds(numWeeks, anchorSundayStr) {
  const anchor = parseLocalDate(anchorSundayStr);
  const end = new Date(anchor);
  const start = new Date(anchor);
  start.setDate(end.getDate() - (numWeeks * 7 - 1));
  return {
    start_date: formatDateISO(start),
    end_date: formatDateISO(end)
  };
}

// Initialize Application
document.addEventListener('DOMContentLoaded', async () => {
  // Initialize BIM Unified Custom Dropdowns
  if (window.BimDropdown) {
    BimDropdown.init('filter-date-range');
    BimDropdown.init('filter-publisher');
    BimDropdown.init('filter-industry', { searchable: true, searchPlaceholder: 'Search industry...' });
    BimDropdown.init('filter-platform');
    BimDropdown.init('filter-format');
    BimDropdown.init('pub-profile-select', { variant: 'compact-pill' });
    BimDropdown.init('ind-profile-select', { variant: 'compact-pill', searchable: true, searchPlaceholder: 'Search industry...' });
  }

  initFilterListeners();
  await fetchFiltersOptions();
  refreshAllDashboard();
  updateHeaderReviewBadge();
});

async function updateHeaderReviewBadge() {
  try {
    const badgeEl = document.getElementById("main-nav-review-badge");
    if (!badgeEl) return;
    const res = await fetch("/api/review/summary");
    if (res.ok) {
      const data = await res.json();
      const count = (data.left_to_review && typeof data.left_to_review.count === 'number') ? data.left_to_review.count : 0;
      badgeEl.textContent = count.toLocaleString();
      const resolveCount = (data.resolve && typeof data.resolve.count === 'number') ? data.resolve.count : ((data.critical && typeof data.critical.count === 'number') ? data.critical.count : 0);
      if (resolveCount > 0) {
        badgeEl.classList.add("badge-resolve");
      } else {
        badgeEl.classList.remove("badge-resolve");
      }
    }
  } catch (e) {
    console.error("Error updating review badge:", e);
  }
}

// Event Listeners for Filters & Dropdowns
function initFilterListeners() {
  const dateSelect = document.getElementById('filter-date-range');
  const customRow = document.getElementById('custom-date-row');
  const customStart = document.getElementById('filter-custom-start');
  const customEnd = document.getElementById('filter-custom-end');

  dateSelect.addEventListener('change', (e) => {
    const val = e.target.value;
    if (customRow) customRow.style.display = 'none';

    if (val === 'latest_1w') {
      const bounds = getDateBounds(1, state.latestCompleteSunday);
      state.filters.start_date = bounds.start_date;
      state.filters.end_date = bounds.end_date;
    } else if (val === 'latest_4w') {
      const bounds = getDateBounds(4, state.latestCompleteSunday);
      state.filters.start_date = bounds.start_date;
      state.filters.end_date = bounds.end_date;
    } else if (val === 'latest_8w') {
      const bounds = getDateBounds(8, state.latestCompleteSunday);
      state.filters.start_date = bounds.start_date;
      state.filters.end_date = bounds.end_date;
    } else if (val === 'latest_12w') {
      const bounds = getDateBounds(12, state.latestCompleteSunday);
      state.filters.start_date = bounds.start_date;
      state.filters.end_date = bounds.end_date;
    } else if (val === 'ytd') {
      const currYear = new Date(state.latestCompleteSunday).getFullYear();
      state.filters.start_date = `${currYear}-01-01`;
      state.filters.end_date = state.latestCompleteSunday;
    } else if (val === 'custom') {
      if (customRow) customRow.style.display = 'flex';
      if (!customStart.value) customStart.value = state.filters.start_date;
      if (!customEnd.value) customEnd.value = state.filters.end_date;
      state.filters.start_date = customStart.value;
      state.filters.end_date = customEnd.value;
    }
    refreshAllDashboard();
  });

  customStart.addEventListener('change', () => {
    if (dateSelect.value === 'custom') {
      state.filters.start_date = customStart.value;
      refreshAllDashboard();
    }
  });

  customEnd.addEventListener('change', () => {
    if (dateSelect.value === 'custom') {
      state.filters.end_date = customEnd.value;
      refreshAllDashboard();
    }
  });

  const filterKeys = [
    { id: 'filter-publisher', key: 'publisher' },
    { id: 'filter-industry', key: 'final_industry' },
    { id: 'filter-platform', key: 'platform' },
    { id: 'filter-format', key: 'display_format' }
  ];

  filterKeys.forEach(({ id, key }) => {
    document.getElementById(id).addEventListener('change', (e) => {
      state.filters[key] = e.target.value;
      refreshAllDashboard();
    });
  });

  document.getElementById('btn-reset-filters').addEventListener('click', () => {
    const bounds = getDateBounds(4, state.latestCompleteSunday);
    state.filters = {
      start_date: bounds.start_date,
      end_date: bounds.end_date,
      publisher: 'All',
      final_industry: 'All',
      platform: 'All',
      display_format: 'All'
    };
    state.selectedPublisher = 'The Straits Times';
    state.selectedIndustry = 'Financial Services (Banking, Insurance, FinTech)';

    dateSelect.value = 'latest_4w';
    if (customRow) customRow.style.display = 'none';
    filterKeys.forEach(({ id }) => {
      const elem = document.getElementById(id);
      if (elem) elem.value = 'All';
    });

    const pubSelect = document.getElementById('pub-profile-select');
    if (pubSelect) pubSelect.value = 'The Straits Times';
    const indSelect = document.getElementById('ind-profile-select');
    if (indSelect) indSelect.value = 'Financial Services (Banking, Insurance, FinTech)';

    if (window.BimDropdown) {
      BimDropdown.sync('filter-date-range');
      filterKeys.forEach(({ id }) => BimDropdown.sync(id));
      BimDropdown.sync('pub-profile-select');
      BimDropdown.sync('ind-profile-select');
    }

    refreshAllDashboard();
  });

  // Profile Dropdown listeners
  const pubDropdown = document.getElementById('pub-profile-select');
  if (pubDropdown) {
    pubDropdown.addEventListener('change', (e) => {
      setSelectedPublisher(e.target.value);
    });
  }

  const indDropdown = document.getElementById('ind-profile-select');
  if (indDropdown) {
    indDropdown.addEventListener('change', (e) => {
      setSelectedIndustry(e.target.value);
    });
  }
}

// Unified Selection Setters for Bidirectional Synchronization
function setSelectedPublisher(pubName) {
  if (!pubName) return;
  state.selectedPublisher = pubName;
  if (window.BimDropdown) {
    BimDropdown.setValue('pub-profile-select', pubName);
  } else {
    const el = document.getElementById('pub-profile-select');
    if (el) el.value = pubName;
  }
  const rows = document.querySelectorAll('#publisher-list .bar-row');
  rows.forEach(r => {
    const lbl = r.querySelector('.bar-row-label');
    if (lbl) {
      r.classList.toggle('active', lbl.textContent.trim() === pubName.trim());
    }
  });
  fetchPublisherAnalysis();
}

function setSelectedIndustry(indName) {
  if (!indName) return;
  state.selectedIndustry = indName;
  if (window.BimDropdown) {
    BimDropdown.setValue('ind-profile-select', indName);
  } else {
    const el = document.getElementById('ind-profile-select');
    if (el) el.value = indName;
  }
  const rows = document.querySelectorAll('#industry-list .lollipop-row');
  rows.forEach(r => {
    const lbl = r.querySelector('.lollipop-label');
    if (lbl) {
      r.classList.toggle('active', lbl.textContent.trim() === indName.trim());
    }
  });
  fetchIndustryAnalysis();
}

// Fetch Filter Dropdown Options
async function fetchFiltersOptions() {
  try {
    const res = await fetch('/api/filters');
    const data = await res.json();
    state.filterOptions = data;

    if (data.max_date) {
      const maxDate = parseLocalDate(data.max_date);
      const day = maxDate.getDay();
      const diffToSunday = day === 0 ? 0 : day;
      const lastSunday = new Date(maxDate);
      lastSunday.setDate(maxDate.getDate() - diffToSunday);
      state.latestCompleteSunday = formatDateISO(lastSunday);

      const bounds = getDateBounds(4, state.latestCompleteSunday);
      state.filters.start_date = bounds.start_date;
      state.filters.end_date = bounds.end_date;
    }

    populateSelect('filter-publisher', data.publishers || []);
    populateSelect('filter-industry', data.industries || []);
    populateSelect('filter-platform', data.platforms || ['Website', 'Facebook', 'Instagram', 'Telegram']);
    populateSelect('filter-format', data.formats || ['Article', 'Video', 'Image', 'Carousel', 'Post']);

    // Sync profile dropdown options
    populateProfileSelect('pub-profile-select', data.publishers || []);
    populateProfileSelect('ind-profile-select', data.industries || []);
  } catch (err) {
    console.error('Error fetching filter options:', err);
  }
}

function populateSelect(elemId, options) {
  const sel = document.getElementById(elemId);
  if (!sel) return;
  const curr = sel.value;
  sel.innerHTML = '<option value="All">All</option>';
  options.forEach(opt => {
    const option = document.createElement('option');
    option.value = opt;
    option.textContent = opt;
    sel.appendChild(option);
  });
  if (curr && options.includes(curr)) {
    sel.value = curr;
  }
  if (window.BimDropdown) {
    BimDropdown.sync(elemId);
  }
}

function populateProfileSelect(elemId, options) {
  const sel = document.getElementById(elemId);
  if (!sel) return;
  const curr = sel.value;
  sel.innerHTML = '';
  options.forEach(opt => {
    const option = document.createElement('option');
    option.value = opt;
    option.textContent = opt;
    sel.appendChild(option);
  });
  if (curr && options.includes(curr)) {
    sel.value = curr;
  } else if (elemId === 'ind-profile-select' && options.includes(state.selectedIndustry)) {
    sel.value = state.selectedIndustry;
  } else if (elemId === 'pub-profile-select' && options.includes(state.selectedPublisher)) {
    sel.value = state.selectedPublisher;
  } else if (options.length > 0) {
    sel.value = options[0];
  }
  if (window.BimDropdown) {
    BimDropdown.sync(elemId);
  }
}

// Refresh Entire Dashboard in Parallel
async function refreshAllDashboard() {
  closeCompanySpotlight();
  try {
    await Promise.all([
      fetchKPISummary(),
      fetchWeeklyTrend(),
      fetchPublisherAnalysis(),
      fetchIndustryAnalysis(),
      fetchCrossMarket(),
      fetchCompetitors()
    ]);
  } catch (err) {
    console.error('Error refreshing dashboard sections in parallel:', err);
  }
}

// 1. KPI Summary
async function fetchKPISummary() {
  try {
    const res = await fetch('/api/dashboard/summary', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(state.filters)
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}: ${res.statusText}`);
    }
    const data = await res.json();

    // Dev logging for missing expected response fields
    const requiredKeys = ['sponsored_content', 'sponsored_packages', 'unique_sponsors', 'multi_publisher_sponsors', 'publishers_reached', 'industries_represented'];
    requiredKeys.forEach(k => {
      if (!(k in data)) {
        console.warn(`[API Warning] Summary response missing expected field: ${k}`);
      }
    });

    // 1. Sponsored Content
    const sc = data.sponsored_content || {};
    const scVal = (typeof sc.exact === 'number' && !isNaN(sc.exact)) ? sc.exact : 0;
    document.getElementById('kpi-content-val').textContent = formatHeadlinePlusVal(scVal);
    document.getElementById('kpi-content-box').title = `Exact value: ${scVal}`;
    renderDelta('kpi-content-delta', sc.pct_change ?? sc.pct_vs_prev_4w, sc.comparison_label);

    // 2. Sponsored Packages
    const sp = data.sponsored_packages || {};
    const spVal = (typeof sp.exact === 'number' && !isNaN(sp.exact)) ? sp.exact : 0;
    document.getElementById('kpi-packages-val').textContent = formatHeadlinePlusVal(spVal);
    document.getElementById('kpi-packages-box').title = `Exact value: ${spVal}`;
    renderDelta('kpi-packages-delta', sp.pct_change ?? sp.pct_vs_prev_4w, sp.comparison_label);

    // 3. Unique Sponsors
    const us = data.unique_sponsors || {};
    const usVal = (typeof us.exact === 'number' && !isNaN(us.exact)) ? us.exact : 0;
    document.getElementById('kpi-sponsors-val').textContent = formatNumber(usVal);
    document.getElementById('kpi-sponsors-box').title = `Exact value: ${usVal}`;
    renderDelta('kpi-sponsors-delta', us.pct_change ?? us.pct_vs_prev_4w, us.comparison_label);

    // 4. Multi-Publisher Sponsors
    const mp = data.multi_publisher_sponsors || {};
    const mpVal = (typeof mp.exact === 'number' && !isNaN(mp.exact)) ? mp.exact : 0;
    const mpPct = (typeof mp.pct_of_sponsors === 'number' && !isNaN(mp.pct_of_sponsors) && isFinite(mp.pct_of_sponsors)) ? mp.pct_of_sponsors : 0;
    document.getElementById('kpi-multi-val').textContent = formatNumber(mpVal);
    document.getElementById('kpi-multi-sub').textContent = `${mpPct}% of sponsors`;
    document.getElementById('kpi-multi-box').title = `Exact value: ${mpVal}`;

    // 5. Publishers Reached
    const pr = data.publishers_reached || {};
    const prActive = (typeof pr.active === 'number' && !isNaN(pr.active)) ? pr.active : 0;
    const prTotal = (typeof pr.total === 'number' && !isNaN(pr.total)) ? pr.total : 0;
    const prPct = (typeof pr.pct_of_monitored === 'number' && !isNaN(pr.pct_of_monitored) && isFinite(pr.pct_of_monitored)) ? pr.pct_of_monitored : 0;
    document.getElementById('kpi-pubs-val').textContent = `${prActive} / ${prTotal}`;
    document.getElementById('kpi-pubs-sub').textContent = `${prPct}% of monitored publishers`;
    document.getElementById('kpi-pubs-box').title = `Exact value: ${prActive} / ${prTotal}`;

    // 6. Industries Represented
    const ir = data.industries_represented || {};
    const irActive = (typeof ir.active === 'number' && !isNaN(ir.active)) ? ir.active : 0;
    const irTotal = (typeof ir.total === 'number' && !isNaN(ir.total)) ? ir.total : 0;
    const irPct = (typeof ir.pct_of_tracked === 'number' && !isNaN(ir.pct_of_tracked) && isFinite(ir.pct_of_tracked)) ? ir.pct_of_tracked : 0;
    document.getElementById('kpi-inds-val').textContent = `${irActive} / ${irTotal}`;
    document.getElementById('kpi-inds-sub').textContent = `${irPct}% of tracked industries`;
    document.getElementById('kpi-inds-box').title = `Exact value: ${irActive} / ${irTotal}`;

  } catch (err) {
    console.error('Error fetching KPI summary:', err);
  }
}

function renderDelta(elemId, pct, comparisonLabel = 'previous period') {
  const elem = document.getElementById(elemId);
  if (!elem) return;
  const labelText = comparisonLabel ? (comparisonLabel.startsWith('vs ') ? comparisonLabel : `vs ${comparisonLabel}`) : 'vs previous period';
  if (pct === 0 || pct === 0.0 || !pct) {
    elem.className = 'kpi-delta neutral';
    elem.textContent = `— 0% ${labelText}`;
  } else {
    const isPos = pct > 0;
    elem.className = `kpi-delta ${isPos ? 'positive' : 'negative'}`;
    elem.textContent = `${isPos ? '↑' : '↓'} ${Math.abs(pct)}% ${labelText}`;
  }
}

// 2. Weekly Trend Line Chart
async function fetchWeeklyTrend() {
  try {
    const res = await fetch('/api/dashboard/weekly-trend', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(state.filters)
    });
    const data = await res.json();

    const labels = data.map(d => d.label || formatWeekRangeLabel(d.week_start));
    const values = data.map(d => d.count);

    renderWeeklyChart(labels, values);
  } catch (err) {
    console.error('Error fetching weekly trend:', err);
  }
}

function renderWeeklyChart(labels, values) {
  const ctx = document.getElementById('trendChart').getContext('2d');
  
  if (state.trendChart) {
    state.trendChart.destroy();
  }

  const gradient = ctx.createLinearGradient(0, 0, 0, 300);
  gradient.addColorStop(0, 'rgba(255, 90, 0, 0.25)');
  gradient.addColorStop(1, 'rgba(255, 90, 0, 0.0)');

  state.trendChart = new Chart(ctx, {
    type: 'line',
    data: {
      labels: labels,
      datasets: [{
        label: 'Sponsored Content Found',
        data: values,
        borderColor: '#FF5A00',
        backgroundColor: gradient,
        borderWidth: 3,
        pointBackgroundColor: '#FF5A00',
        pointBorderColor: '#FFFFFF',
        pointBorderWidth: 2,
        pointRadius: 6,
        pointHoverRadius: 8,
        fill: true,
        tension: 0.3
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: '#0C0E1A',
          titleColor: '#FFFFFF',
          bodyColor: '#FF5A00',
          padding: 12,
          cornerRadius: 6,
          callbacks: {
            label: (context) => ` Sponsored Content: ${context.raw}`
          }
        }
      },
      scales: {
        x: {
          grid: { display: false },
          ticks: { color: '#667085', font: { family: 'Inter', size: 12 } }
        },
        y: {
          grid: { color: '#F2F4F7' },
          ticks: { color: '#667085', font: { family: 'Inter', size: 12 } },
          beginAtZero: true
        }
      }
    }
  });
}

// Render Skeleton Placeholder during profile load
function showPublisherProfileSkeleton() {
  const body = document.getElementById('pub-profile-body');
  if (!body) return;
  body.innerHTML = `
    <div class="profile-summary-band">
      <div class="prof-kpi"><div class="skeleton-box skeleton-text-lg" style="margin:0 auto 4px auto;"></div><div class="skeleton-box skeleton-text-sm" style="margin:0 auto;"></div></div>
      <div class="prof-kpi"><div class="skeleton-box skeleton-text-lg" style="margin:0 auto 4px auto;"></div><div class="skeleton-box skeleton-text-sm" style="margin:0 auto;"></div></div>
      <div class="prof-kpi"><div class="skeleton-box skeleton-text-lg" style="margin:0 auto 4px auto;"></div><div class="skeleton-box skeleton-text-sm" style="margin:0 auto;"></div></div>
    </div>
    <div class="profile-sub-grid">
      <div class="sub-vis-card"><div class="sub-vis-title">Top Industries</div><div class="skeleton-box skeleton-bar-row"></div><div class="skeleton-box skeleton-bar-row"></div><div class="skeleton-box skeleton-bar-row"></div></div>
      <div class="sub-vis-card"><div class="sub-vis-title">Top Companies</div><div class="skeleton-box skeleton-bar-row"></div><div class="skeleton-box skeleton-bar-row"></div><div class="skeleton-box skeleton-bar-row"></div></div>
      <div class="sub-vis-card"><div class="sub-vis-title">Format Mix</div><div class="skeleton-box skeleton-bar-row" style="height:12px;"></div></div>
    </div>
  `;
}

function showIndustryProfileSkeleton() {
  const body = document.getElementById('ind-profile-body');
  if (!body) return;
  body.innerHTML = `
    <div class="profile-summary-band">
      <div class="prof-kpi"><div class="skeleton-box skeleton-text-lg" style="margin:0 auto 4px auto;"></div><div class="skeleton-box skeleton-text-sm" style="margin:0 auto;"></div></div>
      <div class="prof-kpi"><div class="skeleton-box skeleton-text-lg" style="margin:0 auto 4px auto;"></div><div class="skeleton-box skeleton-text-sm" style="margin:0 auto;"></div></div>
      <div class="prof-kpi"><div class="skeleton-box skeleton-text-lg" style="margin:0 auto 4px auto;"></div><div class="skeleton-box skeleton-text-sm" style="margin:0 auto;"></div></div>
    </div>
    <div class="profile-sub-grid">
      <div class="sub-vis-card"><div class="sub-vis-title">Top Companies</div><div class="skeleton-box skeleton-bar-row"></div><div class="skeleton-box skeleton-bar-row"></div><div class="skeleton-box skeleton-bar-row"></div></div>
      <div class="sub-vis-card"><div class="sub-vis-title">Top Publishers Used</div><div class="skeleton-box skeleton-bar-row"></div><div class="skeleton-box skeleton-bar-row"></div><div class="skeleton-box skeleton-bar-row"></div></div>
      <div class="sub-vis-card"><div class="sub-vis-title">Format Mix</div><div class="skeleton-box skeleton-bar-row" style="height:12px;"></div></div>
    </div>
  `;
}

// 3. Publisher Analysis
async function fetchPublisherAnalysis() {
  showPublisherProfileSkeleton();
  try {
    const payload = { ...state.filters, selected_publisher: state.selectedPublisher };
    const res = await fetch('/api/dashboard/publishers', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    const data = await res.json();

    const listElem = document.getElementById('publisher-list');
    listElem.innerHTML = '';
    const maxVal = data.top_publishers[0]?.count || 1;

    data.top_publishers.forEach(item => {
      const logoUrl = getPublisherLogo(item.publisher);
      const row = document.createElement('div');
      row.className = `bar-row ${item.publisher === state.selectedPublisher ? 'active' : ''}`;
      
      row.innerHTML = `
        <div class="bar-row-logo">
          ${logoUrl ? `<img src="${logoUrl}" alt="${item.publisher}" onerror="this.style.display='none'">` : ''}
        </div>
        <div class="bar-row-label" title="${item.publisher}">${item.publisher}</div>
        <div class="bar-row-track">
          <div class="bar-row-fill" style="width: ${(item.count / maxVal) * 100}%"></div>
        </div>
        <div class="bar-row-value">${formatNumber(item.count)} (${item.percentage}%)</div>
      `;

      row.addEventListener('click', () => {
        setSelectedPublisher(item.publisher);
      });

      listElem.appendChild(row);
    });

    // Update Profile Dropdown & Profile Body HTML
    const currentPub = data.selected_publisher || state.selectedPublisher;
    if (window.BimDropdown) {
      BimDropdown.setValue('pub-profile-select', currentPub);
    } else {
      const pubSelect = document.getElementById('pub-profile-select');
      if (pubSelect) pubSelect.value = currentPub;
    }

    const m = data.metrics || {};
    const body = document.getElementById('pub-profile-body');
    body.innerHTML = `
      <div class="profile-summary-band">
        <div class="prof-kpi">
          <div class="prof-kpi-val" id="pub-kpi-content">${formatNumber(m.sponsored_content)}</div>
          <div class="prof-kpi-lbl">Sponsored Content</div>
        </div>
        <div class="prof-kpi">
          <div class="prof-kpi-val" id="pub-kpi-packages">${formatNumber(m.sponsored_packages)}</div>
          <div class="prof-kpi-lbl">Packages</div>
        </div>
        <div class="prof-kpi">
          <div class="prof-kpi-val" id="pub-kpi-sponsors">${formatNumber(m.unique_sponsors)}</div>
          <div class="prof-kpi-lbl">Unique Sponsors</div>
        </div>
      </div>

      <div class="profile-sub-grid">
        <div class="sub-vis-card">
          <div class="sub-vis-title">Top Industries</div>
          <div id="pub-profile-industries" class="static-bar-list"></div>
        </div>
        <div class="sub-vis-card">
          <div class="sub-vis-title">Top Companies</div>
          <div id="pub-profile-companies" class="clickable-bar-list"></div>
        </div>
        <div class="sub-vis-card">
          <div class="sub-vis-title">Format Mix</div>
          <div id="pub-profile-formats" class="segmented-format-wrapper"></div>
        </div>
      </div>
    `;

    renderBarSubList('pub-profile-industries', data.profile.top_industries, false, false);
    renderCompanySubList('pub-profile-companies', data.profile.top_companies, 'publisher-spotlight-container', data.selected_publisher, 'package');
    renderSegmentedFormatMix('pub-profile-formats', data.profile.format_mix);

  } catch (err) {
    console.error('Error fetching publisher analysis:', err);
  }
}

// 4. Industry Analysis (Lollipop / Ranked-Dot Chart)
async function fetchIndustryAnalysis() {
  showIndustryProfileSkeleton();
  try {
    const payload = { ...state.filters, selected_industry: state.selectedIndustry };
    const res = await fetch('/api/dashboard/industries', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    const data = await res.json();

    const listElem = document.getElementById('industry-list');
    listElem.innerHTML = '';
    const maxVal = data.top_industries[0]?.count || 1;

    data.top_industries.forEach(item => {
      const row = document.createElement('div');
      row.className = `lollipop-row ${item.industry === state.selectedIndustry ? 'active' : ''}`;
      
      const pctWidth = Math.max((item.count / maxVal) * 100, 4);
      row.innerHTML = `
        <div class="lollipop-label" title="${item.industry}">${item.industry}</div>
        <div class="lollipop-track">
          <div class="lollipop-line" style="width: ${pctWidth}%"></div>
          <div class="lollipop-dot" style="left: ${pctWidth}%"></div>
        </div>
        <div class="lollipop-value">${formatNumber(item.count)} (${item.percentage}%)</div>
      `;

      row.addEventListener('click', () => {
        setSelectedIndustry(item.industry);
      });

      listElem.appendChild(row);
    });

    // Update Profile Dropdown & Profile Body HTML
    const currentInd = data.selected_industry || state.selectedIndustry;
    if (window.BimDropdown) {
      BimDropdown.setValue('ind-profile-select', currentInd);
    } else {
      const indSelect = document.getElementById('ind-profile-select');
      if (indSelect) indSelect.value = currentInd;
    }

    const m = data.metrics || {};
    const body = document.getElementById('ind-profile-body');
    body.innerHTML = `
      <div class="profile-summary-band">
        <div class="prof-kpi">
          <div class="prof-kpi-val" id="ind-kpi-content">${formatNumber(m.sponsored_content)}</div>
          <div class="prof-kpi-lbl">Sponsored Content</div>
        </div>
        <div class="prof-kpi">
          <div class="prof-kpi-val" id="ind-kpi-packages">${formatNumber(m.sponsored_packages)}</div>
          <div class="prof-kpi-lbl">Packages</div>
        </div>
        <div class="prof-kpi">
          <div class="prof-kpi-val" id="ind-kpi-sponsors">${formatNumber(m.unique_sponsors)}</div>
          <div class="prof-kpi-lbl">Unique Sponsors</div>
        </div>
      </div>

      <div class="profile-sub-grid">
        <div class="sub-vis-card">
          <div class="sub-vis-title">Top Companies</div>
          <div id="ind-profile-companies" class="clickable-bar-list"></div>
        </div>
        <div class="sub-vis-card">
          <div class="sub-vis-title">Top Publishers Used</div>
          <div id="ind-profile-publishers" class="static-bar-list"></div>
        </div>
        <div class="sub-vis-card">
          <div class="sub-vis-title">Format Mix</div>
          <div id="ind-profile-formats" class="segmented-format-wrapper"></div>
        </div>
      </div>
    `;

    renderCompanySubList('ind-profile-companies', data.profile.top_companies, 'industry-spotlight-container', data.selected_industry, 'publisher');
    renderBarSubList('ind-profile-publishers', data.profile.top_publishers, true, false);
    renderSegmentedFormatMix('ind-profile-formats', data.profile.format_mix);

  } catch (err) {
    console.error('Error fetching industry analysis:', err);
  }
}

// Render Sub lists (Industries / Publishers)
function renderBarSubList(elemId, items, showLogos = false, showPercentage = false, totalCount = null) {
  const container = document.getElementById(elemId);
  if (!container) return;
  container.innerHTML = '';
  if (!items || items.length === 0) {
    container.innerHTML = '<div style="font-size:12px; color:#98A2B3; padding:8px 0;">No data</div>';
    return;
  }
  const maxVal = items[0]?.count || 1;

  items.forEach(item => {
    const logoUrl = showLogos ? getPublisherLogo(item.name) : null;
    const row = document.createElement('div');
    row.className = 'bar-row';
    
    const pct = (showPercentage && totalCount && totalCount > 0)
      ? Math.round((item.count / totalCount) * 100)
      : (showPercentage && item.percentage !== undefined ? item.percentage : null);

    row.innerHTML = `
      ${showLogos ? `<div class="bar-row-logo">${logoUrl ? `<img src="${logoUrl}" alt="${escapeHtml(item.name)}" onerror="this.style.display='none'">` : ''}</div>` : ''}
      <div class="bar-row-label" title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</div>
      <div class="bar-row-track">
        <div class="bar-row-fill" style="width: ${(item.count / maxVal) * 100}%"></div>
      </div>
      <div class="bar-row-value">
        <span>${formatNumber(item.count)}</span>
        ${pct !== null && pct !== undefined ? `<span class="bar-pct-val" style="color:var(--primary-orange, #FF5A00); font-size:10px; font-weight:600; margin-left:3px;">(${pct}%)</span>` : ''}
      </div>
    `;
    container.appendChild(row);
  });
}

// Render Company Sub list with subtle secondary indicator & Spotlight Click Trigger
function renderCompanySubList(elemId, items, targetContainerId, sourceContext, indicatorType = 'publisher') {
  const container = document.getElementById(elemId);
  if (!container) return;
  container.innerHTML = '';
  if (!items || items.length === 0) {
    container.innerHTML = '<div style="font-size:12px; color:#98A2B3; padding:8px 0;">No data</div>';
    return;
  }

  items.forEach(item => {
    const row = document.createElement('div');
    row.className = 'company-clickable-row';
    
    let subText = '';
    if (indicatorType === 'package') {
      if (item.package_count && item.package_count > 0) {
        const pkgLabel = item.package_count === 1 ? 'package' : 'packages';
        subText = `${item.package_count} ${pkgLabel}`;
      }
    } else {
      if (item.publishers_used && item.publishers_used > 1) {
        const pubLabel = item.publishers_used === 1 ? 'publisher' : 'publishers';
        subText = `${item.publishers_used} ${pubLabel}`;
      }
    }

    row.innerHTML = `
      <div class="company-name-label" title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</div>
      <span class="company-sub-meta">${subText ? escapeHtml(subText) : ''}</span>
      <span class="company-count-val">${item.count}</span>
    `;

    row.addEventListener('click', () => {
      openCompanySpotlight(targetContainerId, item.name, sourceContext);
    });

    container.appendChild(row);
  });
}

// Render Segmented Horizontal Distribution Format Mix
function renderSegmentedFormatMix(elemId, formatItems) {
  const container = document.getElementById(elemId);
  if (!container) return;
  container.innerHTML = '';

  if (!formatItems || formatItems.length === 0) {
    container.innerHTML = '<div style="font-size:12px; color:#98A2B3; padding:8px 0;">No format data available</div>';
    return;
  }

  const strip = document.createElement('div');
  strip.className = 'segmented-bar-strip';

  const legend = document.createElement('div');
  legend.className = 'segmented-bar-legend';

  const colors = {
    'Article': '#FF5A00',
    'Video': '#FF8A3D',
    'Image': '#FFB870',
    'Carousel': '#FFE0C2',
    'Post': '#D0D5DD',
    'Reel': '#FF8A3D'
  };

  let totalPct = 0;
  formatItems.forEach(item => {
    const pct = typeof item.percentage === 'number' ? item.percentage : (typeof item.share_pct === 'number' ? item.share_pct : 0);
    if (pct > 0) {
      totalPct += pct;
      const seg = document.createElement('div');
      seg.className = 'segmented-bar-seg';
      seg.style.width = `${pct}%`;
      seg.style.backgroundColor = colors[item.format] || '#FF5A00';
      seg.title = `${item.format}: ${pct}% (${item.count})`;
      strip.appendChild(seg);

      const legItem = document.createElement('div');
      legItem.className = 'segmented-legend-item';
      legItem.innerHTML = `
        <span class="segmented-dot" style="background-color:${colors[item.format] || '#FF5A00'}"></span>
        <span class="segmented-legend-text">${item.format} <strong>${pct}%</strong> <span class="segmented-count">(${item.count})</span></span>
      `;
      legend.appendChild(legItem);
    }
  });

  if (totalPct === 0) {
    container.innerHTML = '<div style="font-size:12px; color:#98A2B3; padding:8px 0;">No format data available</div>';
    return;
  }

  container.appendChild(strip);
  container.appendChild(legend);
}

function getContentExplorerUrl(extraFilters = {}) {
  const currentFilters = { ...state.filters, ...extraFilters };
  const params = new URLSearchParams();

  if (currentFilters.start_date) params.set('start_date', currentFilters.start_date);
  if (currentFilters.end_date) params.set('end_date', currentFilters.end_date);
  if (currentFilters.publisher && currentFilters.publisher !== 'All') params.set('publisher', currentFilters.publisher);
  if (currentFilters.final_industry && currentFilters.final_industry !== 'All') params.set('industry', currentFilters.final_industry);
  if (currentFilters.platform && currentFilters.platform !== 'All') params.set('platform', currentFilters.platform);
  if (currentFilters.display_format && currentFilters.display_format !== 'All') params.set('display_format', currentFilters.display_format);
  if (currentFilters.company && currentFilters.company !== 'All') params.set('company', currentFilters.company);
  if (currentFilters.sponsor && currentFilters.sponsor !== 'All') params.set('company', currentFilters.sponsor);
  if (currentFilters.search && String(currentFilters.search).trim()) params.set('search', String(currentFilters.search).trim());

  const qStr = params.toString();
  return qStr ? `/content?${qStr}` : '/content';
}

// Company Spotlight Expansion Component
async function openCompanySpotlight(containerId, companyName, sourceContext) {
  closeCompanySpotlight();

  const container = document.getElementById(containerId);
  if (!container) return;

  container.style.display = 'block';
  container.innerHTML = '<div style="padding:20px; color:#667085;">Loading Company Spotlight...</div>';
  state.activeSpotlightCompany = companyName;

  try {
    const res = await fetch('/api/dashboard/company-spotlight', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        filters: state.filters,
        company_name: companyName,
        source_context: sourceContext
      })
    });
    const data = await res.json();

    const m = data.metrics || {};
    const card = document.createElement('div');
    card.className = 'card company-spotlight-card';

    // Recent content rows HTML
    let recentRowsHtml = '';
    if (!data.recent_content || data.recent_content.length === 0) {
      recentRowsHtml = '<div style="font-size:12px; color:#98A2B3; padding:12px;">No sponsored content found for this company in the selected period.</div>';
    } else {
      recentRowsHtml = `
        <div class="spotlight-table-wrapper">
          <table class="data-table spotlight-table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Publisher</th>
                <th>Platform</th>
                <th>Format</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              ${data.recent_content.map(r => {
                const targetUrl = r.click_url || (r.content_url && r.content_url !== '#' ? r.content_url : null);
                const actionBtn = targetUrl 
                  ? `<a href="${targetUrl}" target="_blank" rel="noopener noreferrer" class="spotlight-action-btn" style="color:#FF5A00 !important; background-color:#FFF3EB !important; border:1px solid #FF5A00 !important; font-weight:600; text-decoration:none; padding:4px 10px; border-radius:4px; font-size:11px; white-space:nowrap; display:inline-flex; align-items:center; gap:4px;">View Content ↗</a>`
                  : `<span style="color:#98A2B3; font-size:11px;">N/A</span>`;

                const rawPlatform = r.dashboard_platform || r.platform || 'Website';
                const displayPlatform = (rawPlatform.toLowerCase() === 'article' || rawPlatform.toLowerCase() === 'web') ? 'Website' : rawPlatform;

                return `
                  <tr>
                    <td style="white-space:nowrap;">${r.published_date || r.date || ''}</td>
                    <td style="white-space:nowrap;">${r.publisher || ''}</td>
                    <td><span class="badge badge-platform">${displayPlatform}</span></td>
                    <td>${r.format || r.content_type || 'Article'}</td>
                    <td style="white-space:nowrap;">${actionBtn}</td>
                  </tr>
                `;
              }).join('')}
            </tbody>
          </table>
        </div>
        <div style="margin-top:10px; text-align:right;">
          <a href="${getContentExplorerUrl({ company: data.company_name })}" class="link-btn" style="font-size:12px; color:#FF5A00; font-weight:600;">View All Content in Explorer ↗</a>
        </div>
      `;
    }

    // Gemini Messaging HTML
    let geminiHtml = '';
    if (data.has_gemini_summary && data.gemini_summary) {
      const g = data.gemini_summary;
      geminiHtml = `
        <div class="gemini-grid">
          <div class="gemini-item"><strong>Top Hook:</strong> ${g.top_hook}</div>
          <div class="gemini-item"><strong>Main Pain Point:</strong> ${g.main_pain_point}</div>
          <div class="gemini-item"><strong>Main Promise:</strong> ${g.main_promise}</div>
          <div class="gemini-item"><strong>Top Offer:</strong> ${g.top_offer}</div>
        </div>
      `;
    } else {
      geminiHtml = `<div class="warning-box">${data.gemini_message}</div>`;
    }

    // Publisher presence list / fallback
    let pubPresenceHtml = '';
    if (data.only_one_publisher) {
      pubPresenceHtml = '<div style="font-size:12px; color:#98A2B3; padding:12px;">Only one publisher detected in the selected period.</div>';
    } else {
      const maxPubVal = data.publishers_used_list[0]?.count || 1;
      pubPresenceHtml = `<div class="bar-list">
        ${data.publishers_used_list.map(p => {
          const logoUrl = getPublisherLogo(p.publisher);
          return `
            <div class="bar-row" style="font-size:11px; padding:2px 0;">
              <div class="bar-row-logo" style="width:24px; height:16px;">${logoUrl ? `<img src="${logoUrl}">` : ''}</div>
              <div class="bar-row-label" style="width:100px;">${p.publisher}</div>
              <div class="bar-row-track" style="height:6px;"><div class="bar-row-fill" style="width:${(p.count/maxPubVal)*100}%"></div></div>
              <div class="bar-row-value" style="width:30px; font-size:11px;">${p.count}</div>
            </div>
          `;
        }).join('')}
      </div>`;
    }

    card.innerHTML = `
      <div class="spotlight-header">
        <div class="spotlight-title-group">
          <h3 class="spotlight-title">Company Spotlight: ${data.company_name}</h3>
          <span class="spotlight-context">Selected from: ${data.source_context || 'Dashboard'}</span>
        </div>
        <button class="close-btn" onclick="closeCompanySpotlight()">✕ Close</button>
      </div>

      <div class="profile-summary-band">
        <div class="prof-kpi">
          <div class="prof-kpi-val">${formatNumber(m.sponsored_content)}</div>
          <div class="prof-kpi-lbl">Sponsored Content</div>
        </div>
        <div class="prof-kpi">
          <div class="prof-kpi-val">${formatNumber(m.sponsored_packages)}</div>
          <div class="prof-kpi-lbl">Packages</div>
        </div>
        <div class="prof-kpi">
          <div class="prof-kpi-val">${formatNumber(m.publishers_used)}</div>
          <div class="prof-kpi-lbl">Publishers Used</div>
        </div>
      </div>

      <div class="spotlight-grid">
        <div class="sub-vis-card">
          <div class="sub-vis-title">Publishers Used</div>
          ${pubPresenceHtml}
        </div>

        <div class="sub-vis-card">
          <div class="sub-vis-title">Format Mix</div>
          <div id="spotlight-fmt-container"></div>
        </div>

        <div class="sub-vis-card spotlight-card-full">
          <div class="sub-vis-title">Recent Sponsored Content</div>
          ${recentRowsHtml}
        </div>

        <div class="sub-vis-card spotlight-card-full">
          <div class="sub-vis-title">Key Messaging (AI Summary)</div>
          ${geminiHtml}
        </div>
      </div>
    `;

    container.innerHTML = '';
    container.appendChild(card);
    renderSegmentedFormatMix('spotlight-fmt-container', data.format_mix);

    container.scrollIntoView({ behavior: 'smooth', block: 'center' });

  } catch (err) {
    console.error('Error opening company spotlight:', err);
    container.innerHTML = '<div style="padding:20px; color:#D92D20;">Failed to load Company Spotlight.</div>';
  }
}

function closeCompanySpotlight() {
  state.activeSpotlightCompany = null;
  const pBox = document.getElementById('publisher-spotlight-container');
  const iBox = document.getElementById('industry-spotlight-container');
  const cBox = document.getElementById('competitor-spotlight-container');
  if (pBox) { pBox.style.display = 'none'; pBox.innerHTML = ''; }
  if (iBox) { iBox.style.display = 'none'; iBox.innerHTML = ''; }
  if (cBox) { cBox.style.display = 'none'; cBox.innerHTML = ''; }
}

// 5. Cross-Market Analysis (Heatmaps)
async function fetchCrossMarket() {
  try {
    const res = await fetch('/api/dashboard/cross-market', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(state.filters)
    });
    const data = await res.json();

    renderHeatmap1('heatmap-ind-pub', data.industry_publisher);
    renderHeatmap2('heatmap-pub-fmt', data.publisher_format);
  } catch (err) {
    console.error('Error fetching cross market heatmaps:', err);
  }
}

function renderHeatmap1(tableId, rawData) {
  const table = document.getElementById(tableId);
  table.innerHTML = '';

  if (!rawData || rawData.length === 0) {
    table.innerHTML = '<tr><td style="padding:20px; color:#98A2B3;">No data available</td></tr>';
    return;
  }

  const rowsSet = new Set();
  const colsSet = new Set();
  const matrix = {};
  let maxCount = 1;

  rawData.forEach(d => {
    rowsSet.add(d.industry);
    colsSet.add(d.publisher);
    if (!matrix[d.industry]) matrix[d.industry] = {};
    matrix[d.industry][d.publisher] = d;
    if (d.count > maxCount) maxCount = d.count;
  });

  const rows = Array.from(rowsSet).slice(0, 8);
  const cols = Array.from(colsSet).slice(0, 6);

  const thead = document.createElement('thead');
  const headerRow = document.createElement('tr');
  headerRow.innerHTML = '<th></th>';
  cols.forEach(col => {
    const logoUrl = getPublisherLogo(col);
    const shortCode = getPublisherShortCode(col);
    headerRow.innerHTML += `
      <th title="${col}">
        ${logoUrl ? `<img src="${logoUrl}" style="height:14px; display:block; margin:0 auto 3px auto;">` : ''}
        ${shortCode}
      </th>
    `;
  });
  thead.appendChild(headerRow);
  table.appendChild(thead);

  const tbody = document.createElement('tbody');
  rows.forEach(row => {
    const tr = document.createElement('tr');
    const shortInd = getIndustryShortCode(row);
    tr.innerHTML = `<th style="text-align:left; font-weight:500;" title="${row}">${shortInd}</th>`;

    cols.forEach(col => {
      const cellData = matrix[row]?.[col];
      const val = cellData?.count || 0;
      
      const td = document.createElement('td');
      if (val > 0) {
        const opacity = 0.15 + (val / maxCount) * 0.85;
        const textColor = opacity > 0.6 ? '#FFFFFF' : '#1D2939';
        td.style.backgroundColor = `rgba(255, 90, 0, ${opacity})`;
        td.style.color = textColor;
        td.textContent = val;
        td.className = 'has-data';
        td.title = `${row} × ${col}\n${cellData.count} Sponsored Content\n${cellData.packages} Packages\n${cellData.sponsors} Sponsors`;
      } else {
        td.className = 'empty-cell';
        td.textContent = '–';
      }
      tr.appendChild(td);
    });

    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
}

function renderHeatmap2(tableId, rawData) {
  const table = document.getElementById(tableId);
  table.innerHTML = '';

  if (!rawData || rawData.length === 0) {
    table.innerHTML = '<tr><td style="padding:20px; color:#98A2B3;">No data available</td></tr>';
    return;
  }

  const canonicalFormats = ['Article', 'Video', 'Image', 'Carousel', 'Post'];
  const cols = (state.filterOptions && Array.isArray(state.filterOptions.formats) && state.filterOptions.formats.length > 0)
    ? state.filterOptions.formats
    : canonicalFormats;
  const matrix = {};
  let maxCount = 1;

  rawData.forEach(d => {
    if (!matrix[d.publisher]) matrix[d.publisher] = {};
    matrix[d.publisher][d.format] = d;
    if (d.count > maxCount) maxCount = d.count;
  });

  const rows = Object.keys(matrix).slice(0, 8);

  const thead = document.createElement('thead');
  const headerRow = document.createElement('tr');
  headerRow.innerHTML = '<th></th>';
  cols.forEach(col => {
    headerRow.innerHTML += `<th>${col}</th>`;
  });
  thead.appendChild(headerRow);
  table.appendChild(thead);

  const tbody = document.createElement('tbody');
  rows.forEach(row => {
    const tr = document.createElement('tr');
    const logoUrl = getPublisherLogo(row);
    const shortCode = getPublisherShortCode(row);
    tr.innerHTML = `
      <th style="text-align:left; font-weight:500;" title="${row}">
        ${logoUrl ? `<img src="${logoUrl}" style="height:12px; display:inline-block; vertical-align:middle; margin-right:4px;">` : ''}
        ${shortCode}
      </th>
    `;

    cols.forEach(col => {
      const cellData = matrix[row]?.[col];
      const val = cellData?.count || 0;
      
      const td = document.createElement('td');
      if (val > 0) {
        const opacity = 0.15 + (val / maxCount) * 0.85;
        const textColor = opacity > 0.6 ? '#FFFFFF' : '#1D2939';
        td.style.backgroundColor = `rgba(255, 90, 0, ${opacity})`;
        td.style.color = textColor;
        td.textContent = val;
        td.className = 'has-data';
        td.title = `${row} × ${col}: ${cellData.count} records (${cellData.share_pct}% share)`;
      } else {
        td.className = 'empty-cell';
        td.textContent = '–';
      }
      tr.appendChild(td);
    });

    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
}

// 2D Circle Packing Physics Helper for Top Companies Packed Bubble Chart
function packBubbles(items, containerWidth, containerHeight) {
  if (!items || items.length === 0) return [];

  const top5 = items.slice(0, 5);
  const maxVal = Math.max(...top5.map(d => d.count), 1);
  const minVal = Math.min(...top5.map(d => d.count), 0);
  const valRange = Math.max(maxVal - minVal, 1);

  // Responsive radius bounds
  let minR = 28;
  let maxR = 56;
  if (containerWidth < 260) {
    minR = 20;
    maxR = 38;
  } else if (containerWidth < 320) {
    minR = 24;
    maxR = 46;
  }

  // Calculate radius using area square-root scaling
  const nodes = top5.map((item, i) => {
    const ratio = maxVal === minVal ? 0.7 : Math.sqrt((item.count - minVal) / valRange);
    const r = Math.round(minR + ratio * (maxR - minR));
    return {
      ...item,
      r,
      x: containerWidth / 2 + Math.cos(i * 1.25) * (i * 12 + 10),
      y: containerHeight / 2 + Math.sin(i * 1.25) * (i * 12 + 10),
      index: i
    };
  });

  const cx = containerWidth / 2;
  const cy = containerHeight / 2;
  const gap = 3;

  for (let iter = 0; iter < 100; iter++) {
    for (let i = 0; i < nodes.length; i++) {
      for (let j = i + 1; j < nodes.length; j++) {
        const a = nodes[i];
        const b = nodes[j];
        let dx = b.x - a.x;
        let dy = b.y - a.y;
        let dist = Math.hypot(dx, dy) || 0.001;
        const minDist = a.r + b.r + gap;

        if (dist < minDist) {
          const overlap = (minDist - dist) / 2;
          const nx = (dx / dist) * overlap;
          const ny = (dy / dist) * overlap;
          a.x -= nx;
          a.y -= ny;
          b.x += nx;
          b.y += ny;
        }
      }
    }

    nodes.forEach(n => {
      n.x += (cx - n.x) * 0.06;
      n.y += (cy - n.y) * 0.06;
      n.x = Math.max(n.r + 2, Math.min(containerWidth - n.r - 2, n.x));
      n.y = Math.max(n.r + 2, Math.min(containerHeight - n.r - 2, n.y));
    });
  }

  return nodes;
}

// 6. Competitor Activity & Creative Signals
async function fetchCompetitors() {
  try {
    const res = await fetch('/api/dashboard/competitors', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(state.filters)
    });
    const data = await res.json();

    // Top Companies Overall (True Packed Bubble Chart - Top 5)
    const compContainer = document.getElementById('competitor-top-companies');
    compContainer.innerHTML = '';
    const validCompanies = (data.top_companies || []).filter(c => c.company && !['others', 'unknown', 'null', 'unclassified'].includes(c.company.toLowerCase().trim()));

    if (!validCompanies || validCompanies.length === 0) {
      compContainer.innerHTML = '<div class="empty-state-centered"><span>No company data available</span></div>';
    } else {
      const packedCanvas = document.createElement('div');
      packedCanvas.className = 'packed-bubble-container';

      // Get current container width or default to 260px
      const rectWidth = compContainer.clientWidth || 260;
      const rectHeight = 250;

      const nodes = packBubbles(validCompanies, rectWidth, rectHeight);

      const warmPalette = [
        { bg: '#FF3B00', border: '#D03000', text: '#FFFFFF', count: '#FFFFFF' },
        { bg: '#FF5A00', border: '#E04A00', text: '#FFFFFF', count: '#FFFFFF' },
        { bg: '#FF7D1A', border: '#E66800', text: '#FFFFFF', count: '#FFFFFF' },
        { bg: '#FF9A42', border: '#F08420', text: '#1D2939', count: '#1D2939' },
        { bg: '#FFB86B', border: '#FFA042', text: '#1D2939', count: '#1D2939' }
      ];

      nodes.forEach((node, idx) => {
        const circle = document.createElement('div');
        circle.className = 'packed-bubble-node';
        const diameter = node.r * 2;
        const col = warmPalette[Math.min(idx, warmPalette.length - 1)];

        circle.style.width = `${diameter}px`;
        circle.style.height = `${diameter}px`;
        circle.style.left = `${Math.round(node.x)}px`;
        circle.style.top = `${Math.round(node.y)}px`;
        circle.style.backgroundColor = col.bg;
        circle.style.borderColor = col.border;

        const nameFontSize = Math.max(Math.round(node.r * 0.22), 10);
        const countFontSize = Math.max(Math.round(node.r * 0.32), 13);
        const maxLen = node.r > 45 ? 14 : (node.r > 35 ? 10 : 7);
        const dispName = node.company.length > maxLen ? node.company.substring(0, maxLen - 2) + '...' : node.company;

        circle.innerHTML = `
          <span class="bubble-node-name" style="color:${col.text}; font-size:${nameFontSize}px;">${dispName}</span>
          <span class="bubble-node-count" style="color:${col.count}; font-size:${countFontSize}px;">${node.count}</span>
        `;

        circle.title = `${node.company}\nSponsored Content: ${node.count}\nSponsored Packages: ${node.packages || 0}\nPublishers Used: ${node.publishers_used || 1}`;

        circle.addEventListener('click', () => {
          openCompanySpotlight('competitor-spotlight-container', node.company, 'Top Competitors');
        });

        packedCanvas.appendChild(circle);
      });

      compContainer.appendChild(packedCanvas);
    }

    // Longest-running Campaigns Horizontal Duration Timeline Visual
    const longContainer = document.getElementById('competitor-longest-campaigns');
    longContainer.innerHTML = '';

    if (data.no_campaigns || !data.longest_campaigns || data.longest_campaigns.length === 0) {
      longContainer.innerHTML = `
        <div class="empty-state-centered">
          <i data-lucide="clock" class="empty-state-icon"></i>
          <span>No Meta campaigns for the selected period</span>
        </div>
      `;
    } else {
      const maxDays = Math.max(...data.longest_campaigns.map(c => c.active_days || 1), 10);
      const step = Math.ceil(maxDays / 4 / 5) * 5 || 5;
      const tickMax = step * 4;
      const ticks = [0, step, step * 2, step * 3, tickMax];

      const wrapper = document.createElement('div');
      wrapper.className = 'timeline-container-wrapper';

      const header = document.createElement('div');
      header.className = 'timeline-scale-header';
      header.innerHTML = ticks.map(t => `<span>${t}d</span>`).join('');
      wrapper.appendChild(header);

      data.longest_campaigns.forEach((item) => {
        const row = document.createElement('div');
        row.className = 'timeline-visual-row';
        row.style.cursor = 'pointer';
        const fillPct = Math.min(100, Math.max(3, Math.round(((item.active_days || 1) / (tickMax || 1)) * 100)));
        const badgeHtml = item.is_active 
          ? `<span class="timeline-status-pill active">ACTIVE</span>` 
          : `<span class="timeline-status-pill inactive">INACTIVE</span>`;
        
        // Date line formatting e.g. "27 Jul 2026 → Active"
        const dateRangeStr = item.start_date ? `${item.start_date} → ${item.end_date}` : (item.end_date || 'Active');
        const secondaryLabel = item.campaign ? item.campaign : dateRangeStr;

        row.innerHTML = `
          <div class="timeline-label-col" title="${escapeHtml(item.company)}\n${escapeHtml(item.full_campaign || item.company)}\n${escapeHtml(dateRangeStr)}">
            <span class="timeline-company-name">${escapeHtml(item.company)}</span>
            <span class="timeline-campaign-title">${escapeHtml(secondaryLabel)}</span>
          </div>
          <div class="timeline-track-area">
            <div class="timeline-baseline"></div>
            <div class="timeline-duration-track" style="width: ${fillPct}%;"></div>
            <div class="timeline-end-dot ${item.is_active ? 'active' : 'ended'}" style="left: ${fillPct}%;"></div>
          </div>
          <div class="timeline-val-badge">
            <span class="timeline-duration-days">${item.active_days}d</span>
            ${badgeHtml}
          </div>
        `;

        row.title = `Company: ${item.company}\nTitle/Campaign: ${item.full_campaign || item.company}\nPublisher: ${item.publisher || 'Meta'}\nPlatform: ${item.platform || 'Meta'}\nStart Date: ${item.start_date || 'N/A'}\nEnd Date: ${item.end_date || 'Active'}\nDuration: ${item.active_days} days (${item.is_active ? 'ACTIVE' : 'INACTIVE'})\n\nClick to view content in Content Explorer ↗`;

        row.addEventListener('click', () => {
          const params = new URLSearchParams();
          if (item.company && item.company !== 'Unknown') params.set('company', item.company);
          if (item.publisher && item.publisher !== 'Unknown') params.set('publisher', item.publisher);
          if (item.raw_start_date) params.set('start_date', item.raw_start_date);
          if (item.raw_end_date) params.set('end_date', item.raw_end_date);
          window.location.href = `/content?${params.toString()}`;
        });

        wrapper.appendChild(row);
      });

      longContainer.appendChild(wrapper);
    }

    if (data.display_note) {
      const noteEl = document.createElement('div');
      noteEl.style.cssText = 'font-size:11px; color:#667085; text-align:center; margin-top:10px; font-style:italic;';
      noteEl.textContent = data.display_note;
      longContainer.appendChild(noteEl);
    }

    // AI Creative Signals
    const creativeContainer = document.getElementById('competitor-creative-signals');
    creativeContainer.innerHTML = '';

    if (!data.has_ai_signals || !data.ai_signals) {
      creativeContainer.innerHTML = `
        <div class="empty-state-centered" style="min-height:160px;">
          <i data-lucide="sparkles" class="empty-state-icon" style="color:#FF5A00;"></i>
          <span style="font-size:12px; color:#B54708;">${data.ai_message || 'Not enough classified content for a creative signal.'}</span>
        </div>
      `;
    } else {
      const s = data.ai_signals;
      creativeContainer.innerHTML = `
        <div class="ai-signal-card">
          <div class="ai-signal-title">Common Pattern</div>
          <div class="ai-signal-desc">${s.common_pattern}</div>
        </div>
        <div class="ai-signal-card" style="margin-top:10px;">
          <div class="ai-signal-title">Potential White Space</div>
          <div class="ai-signal-desc">${s.white_space}</div>
        </div>
      `;
    }

    // Re-initialize Lucide icons for dynamically added elements
    if (window.lucide) lucide.createIcons();

  } catch (err) {
    console.error('Error fetching competitor signals:', err);
  }
}

// Debounced window resize handler to dynamically repack bubbles on viewport resize
let resizeTimer = null;
window.addEventListener('resize', () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => {
    fetchCompetitors();
  }, 150);
});
