// Global Application State
if (window.Chart && window.Chart.defaults) {
  Chart.defaults.font.family = "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
  Chart.defaults.font.size = 12;
  Chart.defaults.color = '#667085';
}

const state = {
  filters: {
    start_date: '2026-07-27',
    end_date: '2026-08-23',
    publisher: 'All',
    final_industry: 'All',
    platform: 'All',
    display_format: 'All',
    sponsor_view: 'individual'
  },
  selectedPublisher: 'AsiaOne',
  selectedIndustry: 'Financial Services (Banking, Insurance, FinTech)',
  activeSpotlightCompany: null,
  trendChart: null,
  brandActivityChart: null,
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

// Format compact number for engagement metrics (e.g. 1.2K, 53.3K, 1.1M)
function formatCompactNumber(num) {
  if (num === null || num === undefined) return '';
  const n = Number(num);
  if (isNaN(n)) return String(num);
  if (n >= 1000000) return (n / 1000000).toFixed(1).replace(/\.0$/, '') + 'M';
  if (n >= 1000) return (n / 1000).toFixed(1).replace(/\.0$/, '') + 'K';
  return n.toLocaleString();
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

// Helper: format YYYY-MM-DD date string to 'DD Mon YYYY'
function formatDateClean(dateStr) {
  if (!dateStr) return '';
  try {
    const cleanStr = String(dateStr).split('T')[0];
    const parts = cleanStr.split('-');
    if (parts.length === 3) {
      const year = parts[0];
      const monthIdx = parseInt(parts[1], 10) - 1;
      const day = parseInt(parts[2], 10);
      const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
      if (monthIdx >= 0 && monthIdx < 12) {
        return `${day} ${months[monthIdx]} ${year}`;
      }
    }
    return dateStr;
  } catch (e) {
    return dateStr;
  }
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
    BimDropdown.init('filter-sponsor-view');
    BimDropdown.init('pub-profile-select', { variant: 'compact-pill' });
    BimDropdown.init('ind-profile-select', { variant: 'compact-pill', searchable: true, searchPlaceholder: 'Search industry...' });
  }

  initFilterListeners();
  initBrandSearchListeners();
  initTelegramListeners();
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
    { id: 'filter-format', key: 'display_format' },
    { id: 'filter-sponsor-view', key: 'sponsor_view' }
  ];

  filterKeys.forEach(({ id, key }) => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener('change', (e) => {
        state.filters[key] = e.target.value;
        refreshAllDashboard();
      });
    }
  });

  document.getElementById('btn-reset-filters').addEventListener('click', () => {
    const bounds = getDateBounds(4, state.latestCompleteSunday);
    state.filters = {
      start_date: bounds.start_date,
      end_date: bounds.end_date,
      publisher: 'All',
      final_industry: 'All',
      platform: 'All',
      display_format: 'All',
      sponsor_view: 'individual'
    };
    state.selectedPublisher = 'AsiaOne';
    state.selectedIndustry = 'Financial Services (Banking, Insurance, FinTech)';

    dateSelect.value = 'latest_4w';
    if (customRow) customRow.style.display = 'none';
    filterKeys.forEach(({ id, key }) => {
      const elem = document.getElementById(id);
      if (elem) elem.value = (key === 'sponsor_view') ? 'individual' : 'All';
    });

    const pubSelect = document.getElementById('pub-profile-select');
    if (pubSelect) pubSelect.value = 'AsiaOne';
    const indSelect = document.getElementById('ind-profile-select');
    if (indSelect) indSelect.value = 'Financial Services (Banking, Insurance, FinTech)';

    if (window.BimDropdown) {
      BimDropdown.sync('filter-date-range');
      filterKeys.forEach(({ id }) => BimDropdown.sync(id));
      BimDropdown.sync('pub-profile-select');
      BimDropdown.sync('ind-profile-select');
    }

    closeBrandIntelligenceDashboard();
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
  const ctaLink = document.querySelector('.cta-btn');
  if (ctaLink) ctaLink.href = getContentExplorerUrl();
  try {
    await Promise.all([
      fetchKPISummary(),
      fetchWeeklyTrend(),
      fetchPublisherAnalysis(),
      fetchIndustryAnalysis(),
      fetchCrossMarket(),
      fetchMarketTelegramEngagement(),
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
  const canvas = document.getElementById('trendChart');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  
  if (state.trendChart) {
    state.trendChart.destroy();
  }

  const datasets = [{
    label: 'Sponsored Content',
    data: values,
    backgroundColor: '#414141',
    hoverBackgroundColor: '#262626',
    borderRadius: 4,
    borderSkipped: false,
    barPercentage: 0.5,
    categoryPercentage: 0.7
  }];

  state.trendChart = new Chart(ctx, {
    type: 'bar',
    data: {
      labels: labels,
      datasets: datasets
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: {
          display: false
        },
        tooltip: {
          backgroundColor: '#16181B',
          titleColor: '#FFFFFF',
          bodyColor: '#FFFFFF',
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
          ticks: { color: '#737373', font: { family: 'Inter', size: 12 } }
        },
        y: {
          grid: { color: '#F2F4F7' },
          ticks: { color: '#737373', font: { family: 'Inter', size: 12 }, precision: 0, beginAtZero: true },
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
    const maxVal = Math.max(...(data.top_publishers || []).map(p => p.count || 0), 1);

    data.top_publishers.forEach(item => {
      const logoUrl = getPublisherLogo(item.publisher);
      const isAsiaOne = item.publisher === 'AsiaOne';
      const row = document.createElement('div');
      row.className = `bar-row ${item.publisher === state.selectedPublisher ? 'active' : ''} ${isAsiaOne ? 'pinned-asiaone' : ''}`.trim();
      
      row.innerHTML = `
        <div class="bar-row-logo">
          ${logoUrl ? `<img src="${logoUrl}" alt="${item.publisher}" onerror="this.style.display='none'">` : ''}
        </div>
        <div class="bar-row-label" title="${item.publisher}">
          <span>${escapeHtml(item.publisher)}</span>
        </div>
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
    const maxVal = Math.max(...(data.top_industries || []).map(i => i.count || 0), 1);

    (data.top_industries || []).forEach(item => {
      const row = document.createElement('div');
      const isZero = !item.count || item.count === 0;
      row.className = `lollipop-row ${item.industry === state.selectedIndustry ? 'active' : ''} ${isZero ? 'is-zero' : ''}`.trim();

      const pctWidth = isZero ? 0 : Math.max((item.count / maxVal) * 100, 4);
      const pctDisplay = item.percentage !== undefined && item.percentage !== null ? item.percentage : 0;
      row.innerHTML = `
        <div class="lollipop-label" title="${escapeHtml(item.industry)}">${escapeHtml(item.industry)}</div>
        <div class="lollipop-track">
          <div class="lollipop-line" style="width: ${pctWidth}%"></div>
          <div class="lollipop-dot" style="left: ${pctWidth}%${isZero ? '; opacity:0.35' : ''}"></div>
        </div>
        <div class="lollipop-value">${formatNumber(item.count || 0)} (${pctDisplay}%)</div>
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
  const maxVal = Math.max(...items.map(i => i.count || 0), 1);

  items.forEach(item => {
    const logoUrl = showLogos ? getPublisherLogo(item.name) : null;
    const isAsiaOne = showLogos && item.name === 'AsiaOne';
    const row = document.createElement('div');
    row.className = `bar-row ${isAsiaOne ? 'pinned-asiaone' : ''}`.trim();
    
    const pct = (showPercentage && totalCount && totalCount > 0)
      ? Math.round((item.count / totalCount) * 100)
      : (showPercentage && item.percentage !== undefined ? item.percentage : null);

    row.innerHTML = `
      ${showLogos ? `<div class="bar-row-logo">${logoUrl ? `<img src="${logoUrl}" alt="${escapeHtml(item.name)}" onerror="this.style.display='none'">` : ''}</div>` : ''}
      <div class="bar-row-label" title="${escapeHtml(item.name)}">
        <span>${escapeHtml(item.name)}</span>
      </div>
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
  if (currentFilters.sponsor_view && currentFilters.sponsor_view !== 'individual') params.set('sponsor_view', currentFilters.sponsor_view);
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
                <th>Engagement</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              ${data.recent_content.map(r => {
                const targetUrl = r.click_url || (r.content_url && r.content_url !== '#' ? r.content_url : null);
                const actionBtn = targetUrl 
                  ? `<a href="${targetUrl}" target="_blank" rel="noopener noreferrer" class="spotlight-action-btn" style="color:#FF6600 !important; background-color:#FFF3EB !important; border:1px solid #FFD1B3 !important; font-weight:700; text-decoration:none; padding:4px 10px; border-radius:4px; font-size:11px; white-space:nowrap; display:inline-flex; align-items:center; gap:4px;">View Content <i data-lucide="external-link" style="width:11px;height:11px;"></i></a>`
                  : `<span style="color:#98A2B3; font-size:11px;">—</span>`;

                const rawPlatform = r.dashboard_platform || r.platform || 'Website';
                const displayPlatform = (rawPlatform.toLowerCase() === 'article' || rawPlatform.toLowerCase() === 'web') ? 'Website' : rawPlatform;

                // Telegram Engagement Formatting
                let engHtml = '<span class="tg-no-engagement">—</span>';
                if (r.telegram_engagement) {
                  const te = r.telegram_engagement;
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

                return `
                  <tr>
                    <td style="white-space:nowrap;">${r.published_date || r.date || ''}</td>
                    <td style="white-space:nowrap;">${r.publisher || ''}</td>
                    <td><span class="badge badge-platform">${displayPlatform}</span></td>
                    <td>${r.format || r.content_type || 'Article'}</td>
                    <td>${engHtml}</td>
                    <td style="white-space:nowrap;">${actionBtn}</td>
                  </tr>
                `;
              }).join('')}
            </tbody>
          </table>
        </div>
        <div style="margin-top:10px; text-align:right;">
          <a href="${getContentExplorerUrl({ company: data.company_name })}" class="link-btn" style="font-size:12px; color:#FF5A00; font-weight:600; display:inline-flex; align-items:center; gap:4px;">View All Content in Explorer <i data-lucide="external-link" style="width:12px;height:12px;"></i></a>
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
          const isAsiaOne = p.publisher === 'AsiaOne';
          const logoUrl = getPublisherLogo(p.publisher);
          return `
            <div class="bar-row ${isAsiaOne ? 'pinned-asiaone' : ''}" style="font-size:11px; padding:2px 0;">
              <div class="bar-row-logo" style="width:24px; height:16px;">${logoUrl ? `<img src="${logoUrl}">` : ''}</div>
              <div class="bar-row-label" style="width:100px;">${p.publisher}</div>
              <div class="bar-row-track" style="height:6px;"><div class="bar-row-fill" style="width:${(p.count/maxPubVal)*100}%"></div></div>
              <div class="bar-row-value" style="width:30px; font-size:11px;">${p.count}</div>
            </div>
          `;
        }).join('')}
      </div>`;
    }

    const hier = data.hierarchy || {};
    let hierarchyHtml = '';
    const parentsArr = Array.isArray(hier.parents) && hier.parents.length > 0
      ? hier.parents
      : (hier.parent ? [hier.parent] : []);
    if (hier.is_child || parentsArr.length > 0 || hier.is_parent || (hier.active_members && hier.active_members.length > 0)) {
      const chips = [];
      if (parentsArr.length > 0) {
        const parentButtonsHtml = parentsArr.map(p =>
          `<button type="button" class="hierarchy-link-btn" data-parent-name="${escapeHtml(p.name)}">${escapeHtml(p.name)}</button>` +
          `${p.relationship_type ? ` <span class="hierarchy-rel-badge">${escapeHtml(p.relationship_type)}</span>` : ''}` +
          `${p.primary_industry ? ` (${escapeHtml(getIndustryShortCode(p.primary_industry))})` : ''}`
        ).join('<span class="hierarchy-sep"> · </span>');
        chips.push(
          `<span class="hierarchy-pill hierarchy-pill-parent">Direct Parent${parentsArr.length > 1 ? 's' : ''}: ${parentButtonsHtml}</span>`
        );
      }
      if (hier.active_members && hier.active_members.length > 0 && (hier.is_parent || hier.active_members.length > 1 || hier.sponsor_view === 'parent_groups')) {
        const memBadges = hier.active_members.map(mem =>
          `<span class="hierarchy-member-badge" title="${escapeHtml(mem.name)}${mem.industry ? ' · ' + escapeHtml(mem.industry) : ''}">${escapeHtml(mem.name)} <strong>(${formatNumber(mem.count)})</strong>${mem.industry ? `<span class="hierarchy-member-ind">${escapeHtml(getIndustryShortCode(mem.industry))}</span>` : ''}</span>`
        ).join('');
        chips.push(`<div class="hierarchy-members-row"><span class="hierarchy-members-label">Group Breakdown (${formatNumber(hier.active_members.length)} active entity${hier.active_members.length > 1 ? ' names' : ''}):</span><div class="hierarchy-members-list">${memBadges}</div></div>`);
      } else if (hier.is_parent && hier.children_count > 0) {
        chips.push(`<span class="hierarchy-pill">Parent Group (${hier.children_count} child sponsor${hier.children_count > 1 ? 's' : ''} in dictionary)</span>`);
      }
      if (chips.length > 0) {
        hierarchyHtml = `<div class="spotlight-hierarchy-band">${chips.join('')}</div>`;
      }
    }

    card.innerHTML = `
      <div class="spotlight-header">
        <div class="spotlight-title-group">
          <h3 class="spotlight-title">Company Spotlight: ${escapeHtml(data.company_name)}</h3>
          <span class="spotlight-context">Selected from: ${escapeHtml(data.source_context || 'Dashboard')}${hier.sponsor_view === 'parent_groups' ? ' · Parent Groups View' : ''}</span>
        </div>
        <button class="close-btn" onclick="closeCompanySpotlight()">✕ Close</button>
      </div>

      ${hierarchyHtml}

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
    card.querySelectorAll('.hierarchy-link-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const pName = btn.getAttribute('data-parent-name');
        if (pName) openCompanySpotlight(containerId, pName, 'Parent Group');
      });
    });
    if (window.lucide) lucide.createIcons();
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

// ==========================================================================
// Global Canonical Brand Search & Brand Intelligence Dashboard
// ==========================================================================
let brandSearchDebounce = null;
let brandSearchActiveIndex = -1;

function initBrandSearchListeners() {
  const input = document.getElementById('global-brand-search');
  const dropdown = document.getElementById('brand-search-autocomplete');
  const clearBtn = document.getElementById('btn-clear-brand-search');
  if (!input || !dropdown) return;

  input.addEventListener('input', (e) => {
    const q = e.target.value.trim();
    if (clearBtn) clearBtn.style.display = q ? 'flex' : 'none';
    clearTimeout(brandSearchDebounce);

    if (!q) {
      dropdown.style.display = 'none';
      dropdown.innerHTML = '';
      closeBrandIntelligenceDashboard();
      return;
    }

    brandSearchDebounce = setTimeout(async () => {
      try {
        const res = await fetch(`/api/dashboard/brand-search?q=${encodeURIComponent(q)}`);
        if (!res.ok) return;
        const matches = await res.json();
        renderBrandSearchDropdown(matches);
      } catch (err) {
        console.error('Brand search error:', err);
      }
    }, 200);
  });

  input.addEventListener('keydown', (e) => {
    const items = dropdown.querySelectorAll('.brand-search-item');
    if (!items || items.length === 0 || dropdown.style.display === 'none') {
      if (e.key === 'Escape') dropdown.style.display = 'none';
      return;
    }

    if (e.key === 'ArrowDown') {
      e.preventDefault();
      brandSearchActiveIndex = (brandSearchActiveIndex + 1) % items.length;
      updateActiveSearchItem(items);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      brandSearchActiveIndex = (brandSearchActiveIndex - 1 + items.length) % items.length;
      updateActiveSearchItem(items);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (brandSearchActiveIndex >= 0 && brandSearchActiveIndex < items.length) {
        items[brandSearchActiveIndex].click();
      } else if (items.length > 0) {
        items[0].click();
      }
    } else if (e.key === 'Escape') {
      dropdown.style.display = 'none';
      brandSearchActiveIndex = -1;
    }
  });

  if (clearBtn) {
    clearBtn.addEventListener('click', () => {
      input.value = '';
      clearBtn.style.display = 'none';
      dropdown.style.display = 'none';
      dropdown.innerHTML = '';
      closeBrandIntelligenceDashboard();
    });
  }

  document.addEventListener('click', (e) => {
    if (!input.contains(e.target) && !dropdown.contains(e.target)) {
      dropdown.style.display = 'none';
      brandSearchActiveIndex = -1;
    }
  });
}

function updateActiveSearchItem(items) {
  items.forEach((item, idx) => {
    if (idx === brandSearchActiveIndex) {
      item.classList.add('selected-item');
      item.scrollIntoView({ block: 'nearest' });
    } else {
      item.classList.remove('selected-item');
    }
  });
}

function renderBrandSearchDropdown(matches) {
  const dropdown = document.getElementById('brand-search-autocomplete');
  const input = document.getElementById('global-brand-search');
  if (!dropdown) return;

  brandSearchActiveIndex = -1;

  if (!matches || matches.length === 0) {
    dropdown.innerHTML = '<div style="padding:12px; font-size:12px; color:var(--text-muted); text-align:center;">No matching canonical brands found</div>';
    dropdown.style.display = 'block';
    return;
  }

  const topMatches = matches.slice(0, 15);
  dropdown.innerHTML = topMatches.map(m => {
    let typeBadge = '';
    if (m.is_parent || m.entity_type === 'PARENT GROUP') {
      const childCount = m.children_count || 0;
      typeBadge = `<span class="badge-parent">Parent Group (${childCount} brands)</span>`;
    } else if (m.is_event) {
      typeBadge = '<span class="badge-event">Event</span>';
    } else {
      typeBadge = '<span class="badge-brand">Brand</span>';
    }

    let metaNote = '';
    if (m.matched_alias) {
      metaNote = `<div class="brand-search-alias">Matched alias: "${escapeHtml(m.matched_alias)}"</div>`;
    } else if (m.parent_names && m.parent_names.length > 0) {
      metaNote = `<div class="brand-search-alias">↳ Parent: ${escapeHtml(m.parent_names.join(', '))}</div>`;
    } else if (m.legal_name && m.legal_name !== m.true_name) {
      metaNote = `<div class="brand-search-alias">${escapeHtml(m.legal_name)}</div>`;
    }

    return `
      <div class="brand-search-item" data-true-name="${escapeHtml(m.true_name)}" data-sponsor-id="${escapeHtml(m.sponsor_id || '')}">
        <div class="brand-search-item-header">
          <span class="brand-search-name">${escapeHtml(m.true_name)}</span>
          <span class="brand-search-id">${escapeHtml(m.sponsor_id || '')}</span>
        </div>
        <div class="brand-search-meta">
          ${typeBadge}
          <span>${escapeHtml(m.primary_industry || 'Unclassified')}</span>
        </div>
        ${metaNote}
      </div>
    `;
  }).join('');

  dropdown.style.display = 'block';

  dropdown.querySelectorAll('.brand-search-item').forEach(item => {
    item.addEventListener('click', () => {
      const name = item.getAttribute('data-true-name');
      const sponsorId = item.getAttribute('data-sponsor-id');
      if (input) input.value = name;
      const clearBtn = document.getElementById('btn-clear-brand-search');
      if (clearBtn) clearBtn.style.display = 'flex';
      dropdown.style.display = 'none';
      renderBrandIntelligenceDashboard(name, 'Canonical Brand Search', sponsorId);
    });
  });
}

async function renderBrandIntelligenceDashboard(companyName, sourceContext = 'Brand Search', sponsorId = null) {
  const section = document.getElementById('brand-intelligence-section');
  const container = document.getElementById('brand-intelligence-container');
  const marketKpiGrid = document.getElementById('market-kpi-grid');
  const brandKpiGrid = document.getElementById('brand-kpi-grid');

  if (!section || !container) return;

  closeCompanySpotlight();

  // 1. Switch View: Hide market overview, show brand intelligence
  if (marketKpiGrid) marketKpiGrid.style.display = 'none';
  if (brandKpiGrid) brandKpiGrid.style.display = 'grid';

  const marketSections = [
    'market-trend-section',
    'market-publisher-section',
    'market-industry-section',
    'market-cross-section',
    'market-telegram-section',
    'market-competitor-section'
  ];
  marketSections.forEach(secId => {
    const el = document.getElementById(secId);
    if (el) el.style.display = 'none';
  });

  section.style.display = 'block';
  container.innerHTML = `
    <div class="brand-intel-card" style="text-align:center; padding:36px; color:var(--text-muted);">
      <div style="font-weight:700; font-size:15px; margin-bottom:8px; color:var(--text-main);">Loading Brand Intelligence for "${escapeHtml(companyName)}"...</div>
      <div style="font-size:12px; color:var(--text-muted);">Aggregating content, cross-publisher presence, coverage opportunity, and Telegram live engagement...</div>
    </div>
  `;
  state.activeSpotlightCompany = companyName;

  try {
    const brandFilters = Object.assign({}, state.filters);
    const dateSelect = document.getElementById('filter-date-range');
    if (!dateSelect || dateSelect.value !== 'custom') {
      delete brandFilters.start_date;
      delete brandFilters.end_date;
    }

    const res = await fetch('/api/dashboard/company-spotlight', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        filters: brandFilters,
        company_name: companyName,
        sponsor_id: sponsorId,
        source_context: sourceContext
      })
    });
    if (!res.ok) throw new Error('Failed to fetch brand intelligence');
    const data = await res.json();
    const m = data.metrics || {};
    const hier = data.hierarchy || {};
    const cov = data.coverage || {
      total_content: m.sponsored_content || 0,
      asiaone_content: 0,
      other_content: m.sponsored_content || 0,
      asiaone_share_pct: 0,
      status_text: 'Active elsewhere, with no observed AsiaOne content'
    };

    // 2. Populate 4 Brand KPIs
    const bkpiContent = document.getElementById('bkpi-content-val');
    const bkpiPackages = document.getElementById('bkpi-packages-val');
    const bkpiPubs = document.getElementById('bkpi-pubs-val');
    const bkpiAo = document.getElementById('bkpi-ao-val');

    if (bkpiContent) bkpiContent.textContent = formatNumber(m.sponsored_content || 0);
    if (bkpiPackages) bkpiPackages.textContent = formatNumber(m.sponsored_packages || 0);
    if (bkpiPubs) bkpiPubs.textContent = formatNumber(m.publishers_used || 0);
    if (bkpiAo) bkpiAo.textContent = formatNumber(cov.asiaone_content || 0);

    // 3. Header Badges & Info
    const canonicalId = hier.sponsor_id || data.sponsor_id || sponsorId || '';
    const primaryInd = hier.primary_industry || '';
    const legalName = hier.legal_name || '';
    const isParent = hier.is_parent || (hier.dictionary_children && hier.dictionary_children.length > 0);
    const entityType = isParent ? 'PARENT GROUP' : (hier.entity_type || (hier.is_event ? 'EVENT' : 'BRAND'));

    // Parents
    const parentsArr = Array.isArray(hier.parents) && hier.parents.length > 0
      ? hier.parents
      : (hier.parent ? [hier.parent] : []);
    
    let parentsHtml = '';
    if (parentsArr.length > 0) {
      parentsHtml = `
        <div style="margin-top:10px; display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
          <span style="font-size:12px; font-weight:700; color:var(--text-muted);">Direct Parent${parentsArr.length > 1 ? 's' : ''}:</span>
          ${parentsArr.map(p => `
            <button type="button" class="brand-jump-btn hierarchy-link-btn" data-parent-name="${escapeHtml(p.name)}" style="background:#FFF3EB; border:1px solid #FFD1B3; color:#FF6600; padding:2px 8px; border-radius:4px; font-size:11px; font-weight:700; cursor:pointer;">
              ${escapeHtml(p.name)} ${p.relationship_type ? `(${escapeHtml(p.relationship_type)})` : ''}
            </button>
          `).join('')}
        </div>
      `;
    }

    // Children
    let childrenHtml = '';
    if (hier.dictionary_children && hier.dictionary_children.length > 0) {
      childrenHtml = `
        <div style="margin-top:8px; display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
          <span style="font-size:12px; font-weight:700; color:var(--text-muted);">Child Entities (${hier.dictionary_children.length}):</span>
          ${hier.dictionary_children.map(c => `
            <button type="button" class="brand-jump-btn hierarchy-link-btn" data-parent-name="${escapeHtml(c.name)}" style="background:#F2F4F7; border:1px solid #E2E5EA; color:#344054; padding:2px 8px; border-radius:4px; font-size:11px; font-weight:600; cursor:pointer;">
              ${escapeHtml(c.name)}
            </button>
          `).join('')}
        </div>
      `;
    }

    // Latest Activity Date
    const latestDateStr = data.latest_activity_date
      ? `<div style="font-size:12px; color:var(--text-muted); margin-top:6px; display:inline-flex; align-items:center; gap:4px;">
           <i data-lucide="calendar" style="width:13px; height:13px; color:var(--text-muted);"></i>
           <span>Latest Activity: <strong style="color:var(--text-main);">${escapeHtml(data.latest_activity_date)}</strong></span>
         </div>`
      : '';

    // 4. Publisher Analysis Bar List (AsiaOne orange, others charcoal #414141)
    const pubList = data.publishers_used_list || [];
    const maxPubVal = Math.max(...pubList.map(p => p.count), 1);
    const pubPresenceHtml = pubList.length === 0
      ? '<div style="font-size:12px; color:var(--text-muted); padding:16px;">No monitored publisher activity detected in the selected period.</div>'
      : `<div class="bar-list">
          ${pubList.map(p => {
            const isAsiaOne = p.publisher === 'AsiaOne';
            const logoUrl = getPublisherLogo(p.publisher);
            const fillWidth = maxPubVal > 0 ? (p.count / maxPubVal) * 100 : 0;
            const barBg = isAsiaOne ? 'var(--primary-orange)' : '#414141';
            const shareNote = p.share_pct !== undefined ? `<span style="font-size:10.5px; color:var(--text-muted); font-weight:normal; margin-left:4px;">(${p.share_pct}%)</span>` : '';
            return `
              <div class="bar-row ${isAsiaOne ? 'pinned-asiaone' : ''}" style="font-size:11.5px; padding:4px 0;">
                <div class="bar-row-logo" style="width:24px; height:16px;">${logoUrl ? `<img src="${logoUrl}">` : ''}</div>
                <div class="bar-row-label" style="width:125px; font-weight:${isAsiaOne ? '700' : '500'}; color:${isAsiaOne ? 'var(--primary-orange)' : 'var(--text-main)'};">${escapeHtml(p.publisher)}</div>
                <div class="bar-row-track" style="height:9px;"><div class="bar-row-fill" style="width:${fillWidth}%; background-color:${barBg};"></div></div>
                <div class="bar-row-value" style="width:58px; font-size:11px; font-weight:700; text-align:right;">${p.count} ${shareNote}</div>
              </div>
            `;
          }).join('')}
        </div>`;

    // 5. AsiaOne Coverage Opportunity Card
    const aoPct = cov.asiaone_share_pct || 0;
    const otherPct = Math.max(0, 100 - aoPct);
    const isAoActive = (cov.asiaone_content || 0) > 0;
    const statusCalloutClass = isAoActive ? 'ao-coverage-status-callout ao-status-active' : ((cov.total_content || 0) === 0 ? 'ao-coverage-status-callout ao-status-none' : 'ao-coverage-status-callout');
    const statusIcon = isAoActive ? 'check' : ((cov.total_content || 0) === 0 ? 'info' : 'alert-circle');

    const coverageOpportunityHtml = `
      <div class="ao-coverage-card">
        <div>
          <h3 class="sub-panel-title" style="margin-bottom:4px;">AsiaOne Coverage Opportunity</h3>
          <p style="font-size:12px; color:var(--text-muted); margin-bottom:14px;">Observed sponsored content share across monitored Singapore media, not advertising market share</p>

          <div class="ao-coverage-metrics-grid">
            <div class="ao-cov-metric-item">
              <span class="ao-cov-metric-val">${cov.total_content}</span>
              <span class="ao-cov-metric-lbl">Total Sponsored</span>
            </div>
            <div class="ao-cov-metric-item">
              <span class="ao-cov-metric-val ao-val-orange">${cov.asiaone_content}</span>
              <span class="ao-cov-metric-lbl">AsiaOne Content</span>
            </div>
            <div class="ao-cov-metric-item">
              <span class="ao-cov-metric-val">${cov.other_content}</span>
              <span class="ao-cov-metric-lbl">Other Outlets</span>
            </div>
            <div class="ao-cov-metric-item">
              <span class="ao-cov-metric-val ao-val-orange">${aoPct}%</span>
              <span class="ao-cov-metric-lbl">Observed Sponsored Share</span>
            </div>
          </div>

          <div class="ao-stacked-bar-container">
            <div class="ao-stacked-bar-header">
              <span style="color:var(--primary-orange); font-weight:700;">Observed Sponsored Share: ${aoPct}%</span>
              <span style="color:#414141; font-weight:600;">Other Publishers: ${otherPct}%</span>
            </div>
            <div class="ao-stacked-bar">
              <div class="ao-stacked-segment-ao" style="width: ${aoPct}%;"></div>
              <div class="ao-stacked-segment-other" style="width: ${otherPct}%;"></div>
            </div>
          </div>
        </div>

        <div class="${statusCalloutClass}">
          <i data-lucide="${statusIcon}" style="width:16px; height:16px; flex-shrink:0;"></i>
          <span>${escapeHtml(cov.status_text)}</span>
        </div>
      </div>
    `;

    // 6. Telegram Engagement Card (Conditional)
    let tgBrandHtml = '';
    const tgSum = data.telegram_summary;
    if (tgSum && tgSum.has_telegram) {
      const vStr = tgSum.total_views !== null && tgSum.total_views !== undefined ? formatCompactNumber(tgSum.total_views) : '—';
      const rStr = tgSum.total_reactions !== null && tgSum.total_reactions !== undefined ? formatCompactNumber(tgSum.total_reactions) : '—';
      let emojiBadges = '<span style="font-size:12px; color:var(--text-muted);">No reactions recorded</span>';
      if (tgSum.reactions_breakdown && Object.keys(tgSum.reactions_breakdown).length > 0) {
        emojiBadges = Object.entries(tgSum.reactions_breakdown).map(([em, cnt]) => `
          <span class="tg-emoji-badge"><span>${escapeHtml(em)}</span> <span>${formatCompactNumber(cnt)}</span></span>
        `).join('');
      }

      tgBrandHtml = `
        <div class="sub-vis-card spotlight-card-full" style="margin-bottom:20px;">
          <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px;">
            <div class="sub-vis-title" style="margin-bottom:0;">Telegram Verified Engagement</div>
            <span class="badge" style="background:#EEF4FF; color:#175CD3; font-size:11px; font-weight:600;">Channel Analytics</span>
          </div>
          <div class="tg-summary-grid">
            <div class="tg-summary-card">
              <div class="tg-summary-label">Observed Posts</div>
              <div class="tg-summary-value">${tgSum.total_posts}</div>
              <div class="tg-summary-sub">Monitored telegram posts</div>
            </div>
            <div class="tg-summary-card">
              <div class="tg-summary-label">Total Views</div>
              <div class="tg-summary-value">${vStr}</div>
              <div class="tg-summary-sub">Verified audience views</div>
            </div>
            <div class="tg-summary-card">
              <div class="tg-summary-label">Total Reactions</div>
              <div class="tg-summary-value">${rStr}</div>
              <div class="tg-summary-sub">Audience reactions</div>
            </div>
            <div class="tg-summary-card tg-reactions-breakdown-card">
              <div class="tg-summary-label">Top Reactions</div>
              <div class="tg-emojis-container">${emojiBadges}</div>
            </div>
          </div>
        </div>
      `;
    }

    // 7. Campaign History Rows
    let recentRowsHtml = '';
    if (!data.recent_content || data.recent_content.length === 0) {
      recentRowsHtml = '<div style="font-size:12px; color:var(--text-muted); padding:20px; text-align:center;">No observed sponsored content records in the selected period.</div>';
    } else {
      recentRowsHtml = `
        <div class="spotlight-table-wrapper" style="overflow-x:auto; max-height:460px;">
          <table class="data-table spotlight-table brand-campaign-history-table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Publisher</th>
                <th>Platform</th>
                <th>Format</th>
                <th>Engagement (Telegram)</th>
                <th>Title / Headline</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              ${data.recent_content.map(r => {
                const targetUrl = r.click_url || (r.content_url && r.content_url !== '#' ? r.content_url : null);
                const actionBtn = targetUrl
                  ? `<a href="${targetUrl}" target="_blank" rel="noopener noreferrer" class="spotlight-action-btn" style="color:#FF6600 !important; background-color:#FFF3EB !important; border:1px solid #FFD1B3 !important; font-weight:700; text-decoration:none; padding:4px 10px; border-radius:4px; font-size:11px; white-space:nowrap; display:inline-flex; align-items:center; gap:4px;">View Content <i data-lucide="external-link" style="width:11px;height:11px;"></i></a>`
                  : `<span style="color:#98A2B3; font-size:11px;">—</span>`;

                const rawPlatform = r.dashboard_platform || r.platform || 'Website';
                const displayPlatform = (rawPlatform.toLowerCase() === 'article' || rawPlatform.toLowerCase() === 'web') ? 'Website' : rawPlatform;

                // Telegram Engagement Formatting
                let engHtml = '<span class="tg-no-engagement">—</span>';
                if (r.telegram_engagement) {
                  const te = r.telegram_engagement;
                  const vPill = (te.views !== null && te.views !== undefined) ? `👁 ${formatCompactNumber(te.views)}` : null;
                  const rPill = (te.reactions_count !== null && te.reactions_count !== undefined) ? `❤️ ${formatCompactNumber(te.reactions_count)}` : null;
                  
                  let tooltip = '';
                  if (te.top_reactions && typeof te.top_reactions === 'object') {
                    tooltip = Object.entries(te.top_reactions).map(([emoji, cnt]) => `${emoji} ${cnt}`).join('  ');
                  }
                  
                  if (vPill || rPill) {
                    engHtml = `
                      <span class="tg-engagement-pill" title="${escapeHtml(tooltip || 'Telegram Live Engagement')}">
                        ${vPill ? `<span class="tg-stat tg-views">${vPill}</span>` : ''}
                        ${rPill ? `<span class="tg-stat tg-reactions">${rPill}</span>` : ''}
                      </span>
                    `;
                  }
                }

                return `
                  <tr>
                    <td style="white-space:nowrap; font-weight:600;">${r.published_date || r.date || ''}</td>
                    <td style="white-space:nowrap;">${escapeHtml(r.publisher || '')}</td>
                    <td><span class="badge badge-platform">${escapeHtml(displayPlatform)}</span></td>
                    <td>${escapeHtml(r.format || r.content_type || 'Article')}</td>
                    <td>${engHtml}</td>
                    <td style="max-width:280px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;" title="${escapeHtml(r.title || '')}">${escapeHtml(r.title || 'Sponsored Content')}</td>
                    <td style="white-space:nowrap;">${actionBtn}</td>
                  </tr>
                `;
              }).join('')}
            </tbody>
          </table>
        </div>
      `;
    }

    container.innerHTML = `
      <div class="brand-intel-card">
        <!-- Identity Header -->
        <div class="brand-intel-header">
          <div>
            <div class="brand-intel-title-row">
              <span class="brand-intel-title">${escapeHtml(data.company_name)}</span>
              ${legalName ? `<span style="font-size:13px; color:var(--text-muted); font-weight:500;">(${escapeHtml(legalName)})</span>` : ''}
              ${canonicalId ? `<span class="brand-id-badge">${escapeHtml(canonicalId)}</span>` : ''}
              <span class="brand-verified-badge"><i data-lucide="check-circle" style="width:12px;height:12px;"></i> Verified Canonical Sponsor</span>
              <span class="brand-type-badge">${escapeHtml(entityType)}</span>
              ${primaryInd ? `<span class="brand-industry-tag">${escapeHtml(primaryInd)}</span>` : ''}
            </div>
            ${latestDateStr}
            ${parentsHtml}
            ${childrenHtml}
          </div>
          <div class="brand-intel-actions">
            <a href="/content?company=${encodeURIComponent(data.company_name)}" class="brand-cta-btn">
              Explore in Content Explorer <i data-lucide="arrow-right" style="width:14px;height:14px;"></i>
            </a>
            <button type="button" class="brand-close-btn" onclick="closeBrandIntelligenceDashboard()">
              ✕ Return to Market Overview
            </button>
          </div>
        </div>

        <!-- Row 1: Publisher Analysis & AsiaOne Coverage Opportunity -->
        <div class="brand-intel-two-col">
          <div class="card panel-card" style="padding:20px;">
            <h3 class="sub-panel-title" style="margin-bottom:4px;">Publisher Analysis</h3>
            <p style="font-size:12px; color:var(--text-muted); margin-bottom:14px;">Distribution of sponsored content across monitored publishers</p>
            ${pubPresenceHtml}
          </div>
          ${coverageOpportunityHtml}
        </div>

        <!-- Row 2: Publishing Activity Over Time (Weekly Charcoal Bar Chart) & Format Mix -->
        <div class="brand-intel-two-col">
          <div class="card panel-card" style="padding:20px;">
            <h3 class="sub-panel-title" style="margin-bottom:4px;">Publishing Activity Over Time (Weekly)</h3>
            <p style="font-size:12px; color:var(--text-muted); margin-bottom:14px;">Weekly burst patterns and campaign continuity</p>
            <div style="height:220px; position:relative;">
              <canvas id="brandActivityChart"></canvas>
            </div>
          </div>
          <div class="card panel-card" style="padding:20px;">
            <h3 class="sub-panel-title" style="margin-bottom:4px;">Content Format Mix</h3>
            <p style="font-size:12px; color:var(--text-muted); margin-bottom:14px;">Observed format breakdown across all publications</p>
            <div id="brand-intel-fmt-container" style="margin-top:12px;"></div>
          </div>
        </div>

        <!-- Telegram Engagement (Conditional) -->
        ${tgBrandHtml}

        <!-- Row 3: Observed Sponsored Campaigns (History) -->
        <div class="sub-vis-card spotlight-card-full" style="margin-top:4px;">
          <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px;">
            <div class="sub-vis-title" style="margin-bottom:0;">Observed Sponsored Campaigns (${(data.recent_content || []).length})</div>
            <span style="font-size:12px; color:var(--text-muted);">Monitored articles and social posts</span>
          </div>
          ${recentRowsHtml}
        </div>
      </div>
    `;

    // Render Weekly Bar Chart for Brand
    renderBrandActivityChart(data.weekly_trend || []);

    // Render Format Mix
    renderSegmentedFormatMix('brand-intel-fmt-container', data.format_mix);

    if (window.lucide) lucide.createIcons();

    // Wire parent/child jump buttons
    container.querySelectorAll('.brand-jump-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const pName = btn.getAttribute('data-parent-name');
        if (pName) {
          const input = document.getElementById('global-brand-search');
          if (input) input.value = pName;
          const clearBtn = document.getElementById('btn-clear-brand-search');
          if (clearBtn) clearBtn.style.display = 'flex';
          renderBrandIntelligenceDashboard(pName, 'Hierarchy Navigation');
        }
      });
    });

    section.scrollIntoView({ behavior: 'smooth', block: 'start' });

  } catch (err) {
    console.error('Error rendering brand intelligence dashboard:', err);
    container.innerHTML = '<div class="brand-intel-card" style="padding:20px; color:#D92D20;">Failed to load Brand Intelligence Dashboard for ' + escapeHtml(companyName) + '.</div>';
  }
}

function renderBrandActivityChart(trendData) {
  const canvas = document.getElementById('brandActivityChart');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  if (state.brandActivityChart) {
    state.brandActivityChart.destroy();
  }
  const labels = (trendData || []).map(d => d.label || formatWeekRangeLabel(d.week_start));
  const values = (trendData || []).map(d => d.count);

  state.brandActivityChart = new Chart(ctx, {
    type: 'bar',
    data: {
      labels: labels,
      datasets: [{
        label: 'Sponsored Content',
        data: values,
        backgroundColor: '#414141',
        hoverBackgroundColor: '#262626',
        borderRadius: 4,
        borderSkipped: false
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: '#16181B',
          titleColor: '#FFFFFF',
          bodyColor: '#FFFFFF',
          padding: 10,
          cornerRadius: 6,
          callbacks: {
            label: (context) => ` Sponsored Content: ${context.raw}`
          }
        }
      },
      scales: {
        x: {
          grid: { display: false },
          ticks: { color: '#737373', font: { family: 'Inter', size: 11 } }
        },
        y: {
          grid: { color: '#F2F4F7' },
          ticks: { color: '#737373', font: { family: 'Inter', size: 11 }, precision: 0, beginAtZero: true },
          beginAtZero: true
        }
      }
    }
  });
}

function closeBrandIntelligenceDashboard() {
  state.activeSpotlightCompany = null;
  delete state.filters.sponsor_id;
  delete state.filters.company;
  delete state.filters.sponsor;

  const section = document.getElementById('brand-intelligence-section');
  const container = document.getElementById('brand-intelligence-container');
  const marketKpiGrid = document.getElementById('market-kpi-grid');
  const brandKpiGrid = document.getElementById('brand-kpi-grid');

  if (section) section.style.display = 'none';
  if (container) container.innerHTML = '';
  if (brandKpiGrid) brandKpiGrid.style.display = 'none';
  if (marketKpiGrid) marketKpiGrid.style.display = 'grid';

  const marketSections = [
    'market-trend-section',
    'market-publisher-section',
    'market-industry-section',
    'market-cross-section',
    'market-telegram-section',
    'market-competitor-section'
  ];
  marketSections.forEach(secId => {
    const el = document.getElementById(secId);
    if (el) el.style.display = 'block';
  });

  const input = document.getElementById('global-brand-search');
  if (input) input.value = '';
  const clearBtn = document.getElementById('btn-clear-brand-search');
  if (clearBtn) clearBtn.style.display = 'none';

  if (state.brandActivityChart) {
    state.brandActivityChart.destroy();
    state.brandActivityChart = null;
  }

  // Restore the 6-KPI Market Overview while preserving user's active date, publisher, industry, platform, format filters
  refreshAllDashboard();
}

// Telegram Listeners & Market-wide Telegram Engagement
function initTelegramListeners() {
  const tgToggleBtn = document.getElementById('btn-toggle-tg-market');
  const tgPostsContainer = document.getElementById('market-tg-posts-container');
  if (tgToggleBtn && tgPostsContainer) {
    tgToggleBtn.addEventListener('click', () => {
      const isHidden = tgPostsContainer.style.display === 'none' || !tgPostsContainer.style.display;
      tgPostsContainer.style.display = isHidden ? 'block' : 'none';
      tgToggleBtn.innerHTML = isHidden
        ? '<i data-lucide="chevron-up" style="width:14px;height:14px;"></i> Hide Recent Posts'
        : '<i data-lucide="list" style="width:14px;height:14px;"></i> View Recent Posts';
      if (window.lucide) lucide.createIcons();
    });
  }
}

async function fetchMarketTelegramEngagement() {
  const postsEl = document.getElementById('market-tg-posts');
  const viewsEl = document.getElementById('market-tg-views');
  const rxEl = document.getElementById('market-tg-reactions');
  const emEl = document.getElementById('market-tg-emojis');
  const tbody = document.getElementById('market-tg-posts-tbody');
  if (!postsEl) return;

  try {
    const res = await fetch('/api/dashboard/telegram-engagement', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(state.filters)
    });
    if (!res.ok) throw new Error('Failed to fetch Telegram engagement');
    const data = await res.json();

    postsEl.textContent = formatNumber(data.total_posts || 0);
    viewsEl.textContent = data.total_views !== null && data.total_views !== undefined
      ? formatCompactNumber(data.total_views)
      : '—';
    rxEl.textContent = data.total_reactions !== null && data.total_reactions !== undefined
      ? formatCompactNumber(data.total_reactions)
      : '—';

    if (emEl) {
      const topEmojis = (data.top_emojis && data.top_emojis.length > 0)
        ? data.top_emojis
        : (data.emoji_breakdown && data.emoji_breakdown.length > 0)
          ? data.emoji_breakdown.slice(0, 10)
          : [];

      if (topEmojis.length > 0) {
        emEl.innerHTML = topEmojis.map(e => `
          <span class="tg-emoji-badge" title="${escapeHtml(e.count)} reactions">
            <span>${escapeHtml(e.emoji)}</span>
            <span>${formatCompactNumber(e.count)}</span>
          </span>
        `).join('');
      } else if (data.total_reactions && data.total_reactions > 0) {
        emEl.innerHTML = '<span style="font-size:12px; color:var(--text-muted);">Emoji breakdown unavailable</span>';
      } else {
        emEl.innerHTML = '<span style="font-size:12px; color:var(--text-muted);">No reactions recorded</span>';
      }
    }

    if (tbody) {
      const postsList = (data.recent_posts && data.recent_posts.length > 0)
        ? data.recent_posts
        : (data.posts && data.posts.length > 0)
          ? data.posts
          : [];

      if (postsList.length > 0) {
        tbody.innerHTML = postsList.map(p => {
          const vStr = p.views !== null && p.views !== undefined ? formatCompactNumber(p.views) : '—';
          const rStr = p.reactions_count !== null && p.reactions_count !== undefined ? formatCompactNumber(p.reactions_count) : '—';
          let emojiHtml = '—';
          if (Array.isArray(p.emoji_breakdown) && p.emoji_breakdown.length > 0) {
            emojiHtml = p.emoji_breakdown.map(e => `${e.emoji} ${e.count}`).join(' ');
          } else if (p.top_reactions && typeof p.top_reactions === 'object' && Object.keys(p.top_reactions).length > 0) {
            emojiHtml = Object.entries(p.top_reactions).map(([em, cnt]) => `${em} ${cnt}`).join(' ');
          } else if (p.reactions_count && p.reactions_count > 0) {
            emojiHtml = 'Breakdown unavailable';
          }
          const postUrl = p.content_url || p.post_url;
          const linkBtn = postUrl
            ? `<a href="${postUrl}" target="_blank" rel="noopener noreferrer" class="spotlight-action-btn" style="color:#FF6600 !important; background-color:#FFF3EB !important; border:1px solid #FFD1B3 !important; font-weight:700; text-decoration:none; padding:3px 8px; border-radius:4px; font-size:11px; white-space:nowrap; display:inline-flex; align-items:center; gap:3px;">View Post <i data-lucide="external-link" style="width:10px;height:10px;"></i></a>`
            : '<span style="color:#98A2B3;">—</span>';
          const titleStr = p.title || p.headline || 'Telegram Post';

          const sponsorHtml = p.sponsor && p.sponsor.trim()
            ? escapeHtml(p.sponsor)
            : '<span style="color:var(--text-muted); font-style:italic;">Unassigned (Pending Review)</span>';

          return `
            <tr>
              <td style="white-space:nowrap; font-weight:600;">${p.published_date || ''}</td>
              <td style="white-space:nowrap;">${escapeHtml(p.publisher || '')}</td>
              <td style="font-weight:600;">${sponsorHtml}</td>
              <td class="num-col" style="text-align:right; font-weight:600;">${vStr}</td>
              <td class="num-col" style="text-align:right; font-weight:600;">${rStr}</td>
              <td style="font-size:11px;">${escapeHtml(emojiHtml)}</td>
              <td style="max-width:260px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;" title="${escapeHtml(titleStr)}">${escapeHtml(titleStr)}</td>
              <td style="white-space:nowrap;">${linkBtn}</td>
            </tr>
          `;
        }).join('');
      } else {
        tbody.innerHTML = '<tr><td colspan="8" style="text-align:center; padding:20px; color:var(--text-muted);">No monitored Telegram posts in this period.</td></tr>';
      }
    }

    if (window.lucide) lucide.createIcons();
  } catch (err) {
    console.error('Error loading market Telegram engagement:', err);
    postsEl.textContent = '—';
    viewsEl.textContent = '—';
    rxEl.textContent = '—';
    if (emEl) emEl.innerHTML = '<span style="font-size:12px; color:var(--text-muted);">Unavailable</span>';
  }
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

    renderHeatmap1('heatmap-ind-pub', data.industry_publisher, {
      all_industries: data.all_industries || [],
      all_publishers: data.all_publishers || []
    });
    renderHeatmap2('heatmap-pub-fmt', data.publisher_format, {
      all_publishers: data.all_publishers || []
    });
  } catch (err) {
    console.error('Error fetching cross market heatmaps:', err);
  }
}

function renderHeatmap1(tableId, rawData, meta = {}) {
  const table = document.getElementById(tableId);
  table.innerHTML = '';

  const matrix = {};
  const indTotals = {};
  const activePubs = new Set();
  let maxCount = 1;

  (rawData || []).forEach(d => {
    activePubs.add(d.publisher);
    if (!matrix[d.industry]) matrix[d.industry] = {};
    matrix[d.industry][d.publisher] = d;
    indTotals[d.industry] = (indTotals[d.industry] || 0) + (d.count || 0);
    if (d.count > maxCount) maxCount = d.count;
  });

  const singleIndFilter = state.filters.final_industry && state.filters.final_industry !== 'All' ? state.filters.final_industry : null;
  const indUniverse = singleIndFilter
    ? [singleIndFilter]
    : Array.from(new Set([...(meta.all_industries || []), ...Object.keys(matrix)]));

  const rows = indUniverse.sort((a, b) => ((indTotals[b] || 0) - (indTotals[a] || 0)) || a.localeCompare(b));

  const singlePubFilter = state.filters.publisher && state.filters.publisher !== 'All' ? state.filters.publisher : null;
  const pubUniverse = singlePubFilter
    ? [singlePubFilter]
    : Array.from(new Set([...(meta.all_publishers || []), ...Array.from(activePubs)]));

  if (rows.length === 0 || pubUniverse.length === 0) {
    table.innerHTML = '<tr><td style="padding:20px; color:#98A2B3;">No data available</td></tr>';
    return;
  }

  const nonA1Cols = pubUniverse.filter(c => c !== 'AsiaOne');
  const cols = pubUniverse.includes('AsiaOne') ? ['AsiaOne', ...nonA1Cols] : pubUniverse;

  const thead = document.createElement('thead');
  const headerRow = document.createElement('tr');
  headerRow.innerHTML = '<th class="heatmap-sticky-corner">Industry</th>';
  cols.forEach(col => {
    const logoUrl = getPublisherLogo(col);
    const shortCode = getPublisherShortCode(col);
    const a1Class = col === 'AsiaOne' ? ' class="heatmap-asiaone-header"' : '';
    headerRow.innerHTML += `
      <th title="${escapeHtml(col)}"${a1Class}>
        ${logoUrl ? `<img src="${logoUrl}" style="height:14px; display:block; margin:0 auto 3px auto;">` : ''}
        ${escapeHtml(shortCode)}
      </th>
    `;
  });
  thead.appendChild(headerRow);
  table.appendChild(thead);

  const tbody = document.createElement('tbody');
  rows.forEach(row => {
    const tr = document.createElement('tr');
    const shortInd = getIndustryShortCode(row);
    const rowTotal = indTotals[row] || 0;
    tr.innerHTML = `<th class="heatmap-row-label${rowTotal === 0 ? ' is-zero' : ''}" title="${escapeHtml(row)} (${rowTotal} records)">${escapeHtml(shortInd)}</th>`;

    cols.forEach(col => {
      const cellData = matrix[row]?.[col];
      const val = cellData?.count || 0;

      const td = document.createElement('td');
      if (val > 0) {
        const opacity = 0.12 + (val / maxCount) * 0.88;
        const textColor = opacity > 0.55 ? '#FFFFFF' : '#262626';
        td.style.backgroundColor = `rgba(38, 38, 38, ${opacity})`;
        td.style.color = textColor;
        td.textContent = val;
        td.className = 'has-data';
        if (col === 'AsiaOne') {
          td.classList.add('heatmap-asiaone-col');
        }
        td.title = `${row} × ${col}\n${cellData.count} Sponsored Content\n${cellData.packages} Packages\n${cellData.sponsors} Sponsors`;
      } else {
        td.className = 'empty-cell';
        if (col === 'AsiaOne') {
          td.classList.add('heatmap-asiaone-col');
        }
        td.textContent = '–';
      }
      tr.appendChild(td);
    });

    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
}

function renderHeatmap2(tableId, rawData, meta = {}) {
  const table = document.getElementById(tableId);
  table.innerHTML = '';

  const canonicalFormats = ['Article', 'Video', 'Image', 'Carousel', 'Post'];
  const cols = (state.filterOptions && Array.isArray(state.filterOptions.formats) && state.filterOptions.formats.length > 0)
    ? state.filterOptions.formats
    : canonicalFormats;
  const matrix = {};
  const pubTotals = {};
  let maxCount = 1;

  (rawData || []).forEach(d => {
    if (!matrix[d.publisher]) matrix[d.publisher] = {};
    matrix[d.publisher][d.format] = d;
    pubTotals[d.publisher] = (pubTotals[d.publisher] || 0) + (d.count || 0);
    if (d.count > maxCount) maxCount = d.count;
  });

  const singlePubFilter = state.filters.publisher && state.filters.publisher !== 'All' ? state.filters.publisher : null;
  const pubUniverse = singlePubFilter
    ? [singlePubFilter]
    : Array.from(new Set([...(meta.all_publishers || []), ...Object.keys(matrix)]));

  if (pubUniverse.length === 0) {
    table.innerHTML = '<tr><td style="padding:20px; color:#98A2B3;">No data available</td></tr>';
    return;
  }

  const nonA1Rows = pubUniverse.filter(p => p !== 'AsiaOne').sort((a, b) => ((pubTotals[b] || 0) - (pubTotals[a] || 0)) || a.localeCompare(b));
  const rows = pubUniverse.includes('AsiaOne') ? ['AsiaOne', ...nonA1Rows] : nonA1Rows;

  const thead = document.createElement('thead');
  const headerRow = document.createElement('tr');
  headerRow.innerHTML = '<th class="heatmap-sticky-corner">Publisher</th>';
  cols.forEach(col => {
    headerRow.innerHTML += `<th>${escapeHtml(col)}</th>`;
  });
  thead.appendChild(headerRow);
  table.appendChild(thead);

  const tbody = document.createElement('tbody');
  rows.forEach(row => {
    const tr = document.createElement('tr');
    if (row === 'AsiaOne') tr.className = 'heatmap-asiaone-row';
    const logoUrl = getPublisherLogo(row);
    const shortCode = getPublisherShortCode(row);
    tr.innerHTML = `
      <th class="heatmap-row-label" title="${escapeHtml(row)}">
        ${logoUrl ? `<img src="${logoUrl}" style="height:12px; display:inline-block; vertical-align:middle; margin-right:4px;">` : ''}
        ${escapeHtml(shortCode)}
      </th>
    `;

    cols.forEach(col => {
      const cellData = matrix[row]?.[col];
      const val = cellData?.count || 0;

      const td = document.createElement('td');
      if (val > 0) {
        const opacity = 0.12 + (val / maxCount) * 0.88;
        const textColor = opacity > 0.55 ? '#FFFFFF' : '#262626';
        td.style.backgroundColor = `rgba(38, 38, 38, ${opacity})`;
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

// 6. Advertiser Intelligence (formerly Competitor Activity & Creative Signals)
async function fetchCompetitors() {
  try {
    const res = await fetch('/api/dashboard/competitors', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(state.filters)
    });
    const data = await res.json();

    // 1. Top Companies Overall (Clean Horizontal Charcoal Bar Rows with expanded usable track width)
    const compContainer = document.getElementById('competitor-top-companies-list') || document.getElementById('competitor-top-companies');
    if (compContainer) {
      compContainer.innerHTML = '';
      const validCompanies = (data.top_companies || []).filter(c => c.company && !['others', 'unknown', 'null', 'unclassified'].includes(c.company.toLowerCase().trim()));

      if (validCompanies.length === 0) {
        compContainer.innerHTML = '<div class="empty-state-centered" style="padding:24px;"><span>No company data available</span></div>';
      } else {
        const maxVal = Math.max(...validCompanies.map(c => c.count || 0), 1);
        validCompanies.slice(0, 10).forEach((item, idx) => {
          const row = document.createElement('div');
          row.className = 'bar-row clickable';
          row.style.cursor = 'pointer';
          row.style.padding = '6px 8px';
          row.style.borderRadius = '4px';

          row.innerHTML = `
            <div style="width:20px; font-size:11px; font-weight:700; color:var(--text-muted); flex-shrink:0;">${idx + 1}</div>
            <div class="bar-row-label" style="flex: 0 1 180px; min-width: 120px;" title="${escapeHtml(item.company)}">
              <span>${escapeHtml(item.company)}</span>
            </div>
            <div class="bar-row-track" style="flex: 1 1 auto; min-width: 80px; max-width: 220px; margin: 0 10px;">
              <div class="bar-row-fill" style="width: ${(item.count / maxVal) * 100}%;"></div>
            </div>
            <div class="bar-row-value" style="flex-shrink: 0;">
              <span>${formatNumber(item.count)}</span>
              ${item.packages ? `<span style="color:var(--text-muted); font-size:10px; margin-left:3px;">(${item.packages} pkg)</span>` : ''}
            </div>
          `;

          row.addEventListener('click', () => {
            renderBrandIntelligenceDashboard(item.company, 'Top Advertisers', item.sponsor_id || null);
          });

          compContainer.appendChild(row);
        });
      }
    }

    // 2. Longest-running Campaigns Horizontal Duration Timeline Visual
    const longContainer = document.getElementById('competitor-longest-campaigns');
    if (longContainer) {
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
          
          const dateRangeStr = item.start_date ? `${item.start_date} → ${item.end_date}` : (item.end_date || 'Active');
          const secondaryLabel = item.campaign ? item.campaign : dateRangeStr;

          row.innerHTML = `
            <div class="timeline-label-col" title="${escapeHtml(item.company)}\n${escapeHtml(item.full_campaign || item.company)}\n${escapeHtml(dateRangeStr)}">
              <span class="timeline-company-name">${escapeHtml(item.company)}</span>
              <span class="timeline-campaign-title">${escapeHtml(secondaryLabel)}</span>
            </div>
            <div class="timeline-track-area">
              <div class="timeline-baseline"></div>
              <div class="timeline-duration-track" style="width: ${fillPct}%; background-color:#414141;"></div>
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
            if (state.filters.sponsor_view === 'parent_groups') params.set('sponsor_view', 'parent_groups');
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
    }

    // Helper: build compact opportunities table HTML
    function buildOppsTable(oppsList, maxRows = null) {
      const slice = maxRows ? oppsList.slice(0, maxRows) : oppsList;
      const table = document.createElement('table');
      table.className = 'opps-compact-table';
      table.innerHTML = `
        <thead>
          <tr>
            <th style="width:24px; text-align:center;">#</th>
            <th style="text-align:left;">Advertiser</th>
            <th style="text-align:left;">Industry</th>
            <th style="text-align:right;">Content</th>
            <th style="text-align:right;">Pubs</th>
            <th style="text-align:right;">Latest Activity</th>
          </tr>
        </thead>
        <tbody>
          ${slice.map((opp, idx) => {
            const rawCount = opp.count !== undefined && opp.count !== null ? opp.count : opp.other_media_count;
            const countVal = (typeof rawCount === 'number' && !isNaN(rawCount)) ? rawCount : (parseInt(rawCount, 10) || 0);
            const pubCount = opp.publisher_count || (Array.isArray(opp.publishers) ? opp.publishers.length : 1);
            const pubsTooltip = escapeHtml(opp.publishers_str || (Array.isArray(opp.publishers) ? opp.publishers.join(', ') : ''));
            const dateStr = formatDateClean(opp.latest_activity || opp.latest_date);
            return `
              <tr class="opp-table-row" style="border-bottom: 1px solid var(--border-light); transition: background 0.15s ease;">
                <td style="text-align:center; font-size:11px; font-weight:600; color:var(--text-muted);">${idx + 1}</td>
                <td>
                  <button type="button" class="opp-company-btn" data-company="${escapeHtml(opp.company)}" data-sponsor-id="${opp.sponsor_id || ''}" title="Click to view Brand Intelligence">
                    ${escapeHtml(opp.company)}
                  </button>
                </td>
                <td style="font-size:11px; color:var(--text-muted); max-width:110px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="${escapeHtml(opp.industry || 'General')}">
                  ${escapeHtml(opp.industry || '—')}
                </td>
                <td style="text-align:right; font-size:12px; font-weight:600; color:#16181B;">${formatNumber(countVal)}</td>
                <td style="text-align:right; font-size:11px; color:var(--text-muted);" title="${pubsTooltip}">
                  ${pubCount} pub${pubCount !== 1 ? 's' : ''}
                </td>
                <td style="text-align:right; font-size:11px; color:var(--text-muted); white-space:nowrap;">${dateStr || '—'}</td>
              </tr>
            `;
          }).join('')}
        </tbody>
      `;

      table.querySelectorAll('.opp-company-btn').forEach(btn => {
        btn.addEventListener('click', (e) => {
          e.preventDefault();
          const modal = document.getElementById('modal-all-opps');
          if (modal) modal.style.display = 'none';
          renderBrandIntelligenceDashboard(btn.dataset.company, 'Advertiser Opportunities', btn.dataset.sponsorId || null);
        });
      });

      return table;
    }

    // 3. AsiaOne Advertiser Opportunities (Compact Ranked Table + View All Modal)
    const oppsContainer = document.getElementById('advertiser-opportunities-list');
    const totalCountEl = document.getElementById('opps-total-count');
    const opps = data.advertiser_opportunities || [];

    if (totalCountEl) {
      totalCountEl.textContent = opps.length;
    }

    if (oppsContainer) {
      oppsContainer.innerHTML = '';
      if (opps.length === 0) {
        oppsContainer.innerHTML = '<div class="empty-state-centered" style="padding:24px;"><span style="font-size:12px; color:var(--text-muted);">No advertiser opportunities observed in selected period</span></div>';
      } else {
        // Display top 5 opportunities in the card
        oppsContainer.appendChild(buildOppsTable(opps, 5));
      }
    }

    // Setup "View All" Modal for Advertiser Opportunities
    const btnViewAll = document.getElementById('btn-view-all-opps');
    const modalAllOpps = document.getElementById('modal-all-opps');
    const modalAllOppsBody = document.getElementById('modal-all-opps-body');
    const btnCloseAllOpps = document.getElementById('btn-close-all-opps');

    if (btnViewAll && modalAllOpps && modalAllOppsBody) {
      btnViewAll.onclick = () => {
        modalAllOppsBody.innerHTML = '';
        if (opps.length === 0) {
          modalAllOppsBody.innerHTML = '<div style="text-align:center; padding:30px; color:var(--text-muted);">No advertiser opportunities available</div>';
        } else {
          modalAllOppsBody.appendChild(buildOppsTable(opps, null));
        }
        modalAllOpps.style.display = 'flex';
      };

      if (btnCloseAllOpps) {
        btnCloseAllOpps.onclick = () => {
          modalAllOpps.style.display = 'none';
        };
      }

      modalAllOpps.onclick = (e) => {
        if (e.target === modalAllOpps) {
          modalAllOpps.style.display = 'none';
        }
      };
    }

    // 4. Recent Sponsored Content Preview
    const recentContainer = document.getElementById('recent-sponsored-content-list');
    if (recentContainer) {
      recentContainer.innerHTML = '';
      const recents = data.recent_sponsored_content || [];
      if (recents.length === 0) {
        recentContainer.innerHTML = '<div class="empty-state-centered" style="padding:24px;"><span style="font-size:12px; color:var(--text-muted);">No recent sponsored content observed</span></div>';
      } else {
        recents.forEach(r => {
          const card = document.createElement('div');
          card.className = 'recent-content-card';
          const pubLogo = getPublisherLogo(r.publisher);
          const rawPlatform = r.platform || 'Website';
          const targetUrl = r.click_url || (r.content_url && r.content_url !== '#' ? r.content_url : null);
          const formattedDate = formatDateClean(r.date || r.published_date);
          const linkHtml = targetUrl
            ? `<a href="${targetUrl}" target="_blank" rel="noopener noreferrer" class="recent-content-title-link" title="${escapeHtml(r.title || 'View content')}">${escapeHtml(r.title || 'Sponsored Content')}</a>`
            : `<span class="recent-content-title-link" style="color:var(--text-muted); cursor:default;">${escapeHtml(r.title || 'Sponsored Content')}</span>`;

          card.innerHTML = `
            <div class="recent-content-top">
              <span class="recent-content-pub-badge">
                ${pubLogo ? `<img src="${pubLogo}" style="height:12px; max-width:16px; object-fit:contain;">` : ''}
                ${escapeHtml(getPublisherShortCode(r.publisher) || r.publisher)}
              </span>
              <span style="display:flex; align-items:center; gap:8px;">
                <span class="recent-content-platform-pill">${escapeHtml(rawPlatform)}</span>
                ${formattedDate ? `<span style="color:var(--text-muted); font-size:11px; font-weight:500;">${formattedDate}</span>` : ''}
              </span>
            </div>
            <div class="recent-content-sponsor" title="Click to view Brand Intelligence">${escapeHtml(r.sponsor || 'Unknown Sponsor')}</div>
            ${linkHtml}
          `;

          const sponsorEl = card.querySelector('.recent-content-sponsor');
          if (sponsorEl) {
            sponsorEl.addEventListener('click', (e) => {
              e.stopPropagation();
              renderBrandIntelligenceDashboard(r.sponsor, 'Recent Sponsored Content', r.sponsor_id || null);
            });
          }

          recentContainer.appendChild(card);
        });
      }
    }

    // Re-initialize Lucide icons for dynamically added elements
    if (window.lucide) lucide.createIcons();

  } catch (err) {
    console.error('Error fetching competitor signals:', err);
  }
}
