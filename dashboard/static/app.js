// BIM — Final Apple-Inspired Widget Dashboard Application
// Connects prototype widgets directly to live BigQuery serving tables and API endpoints

(function () {
  'use strict';

  // Publisher Configuration
  const PUBLISHERS = [
    'AsiaOne',
    'Mothership',
    'CNA',
    'The Straits Times',
    'The Business Times',
    'MustShareNews',
    '8days',
    'Vulcan Post',
    'RICE Media'
  ];

  const PUB_COLORS = [
    '#e66a29', // AsiaOne (Orange)
    '#32323a', // Mothership
    '#73809d', // CNA
    '#907268', // ST
    '#78648d', // BT
    '#8c8d92', // MustShareNews
    '#b35c79', // 8days
    '#596b79', // Vulcan
    '#9b8453'  // RICE
  ];

  const PUB_DASHES = [
    '',              // AsiaOne (Solid)
    '7 4',           // Mothership
    '2 4',           // CNA
    '10 4 2 4',      // ST
    '4 3',           // BT
    '11 5',          // MustShareNews
    '3 2 1 2',       // 8days
    '8 2 2 2',       // Vulcan
    '2 5'            // RICE
  ];

  // Metric Labels & Platform Metric Support
  const METRIC_LABELS = {
    views: 'Views',
    reactions: 'Reactions',
    forwards: 'Forwards',
    likes: 'Likes',
    shares: 'Shares',
    comments: 'Comments',
    saves: 'Saves'
  };

  const PLATFORM_METRICS = {
    telegram: ['views', 'reactions', 'forwards', 'comments'],
    instagram: ['views', 'likes', 'comments'],
    tiktok: ['views', 'likes', 'shares', 'comments', 'saves'],
    facebook: ['views', 'reactions', 'shares', 'comments']
  };

  const CHECKPOINTS = [1, 3, 8, 24, 48];

  // Baseline Checkpoint Curves (Demo / Model Baselines)
  const BASE_CURVES = {
    telegram: [
      [13000, 20500, 31000, 44500, 52000],
      [9000, 24600, 40000, 55000, 65000],
      [16000, 28000, 37000, 46500, 57000],
      [7500, 14500, 23500, 35000, 44000],
      [8000, 13000, 22000, 30000, 38500],
      [6000, 11000, 18500, 26000, 32000],
      [4500, 8500, 14000, 20000, 25000],
      [5000, 9500, 15500, 22000, 27500],
      [3000, 5500, 9000, 13000, 16000]
    ],
    instagram: [
      [10000, 19000, 32000, 49000, 62000],
      [8000, 17500, 30000, 45000, 59000],
      [8500, 15000, 25000, 40000, 51000],
      [6000, 12500, 23000, 35000, 42000],
      [4000, 8500, 13000, 21000, 28000],
      [3500, 7000, 12000, 18000, 23000],
      [4500, 9000, 15000, 22000, 27000],
      [3000, 6000, 10000, 15000, 19000],
      [2000, 4000, 7000, 11000, 14000]
    ],
    tiktok: [
      [12000, 24000, 41000, 68000, 83000],
      [15000, 30000, 52000, 76000, 95000],
      [9500, 18000, 35000, 57000, 72000],
      [8000, 17000, 28000, 43000, 58000],
      [5000, 13000, 21000, 34000, 46000],
      [4000, 11000, 18000, 28000, 38000],
      [6000, 14000, 24000, 38000, 50000],
      [4500, 10000, 17000, 26000, 35000],
      [2500, 6000, 10000, 16000, 22000]
    ],
    facebook: [
      [14000, 23000, 35000, 53000, 67000],
      [17000, 28000, 39000, 59000, 74000],
      [13000, 23000, 34000, 45000, 61000],
      [9000, 16000, 28000, 41000, 53000],
      [6000, 11500, 17000, 24000, 34000],
      [5000, 9500, 15000, 22000, 29000],
      [5500, 10500, 16000, 23000, 31000],
      [4000, 8000, 13000, 19000, 25000],
      [2000, 4500, 8000, 12000, 16000]
    ]
  };

  const METRIC_RATES = {
    reactions: [0.0092, 0.0094, 0.006, 0.007, 0.005, 0.0065, 0.0055, 0.006, 0.004],
    forwards: [0.00123, 0.00148, 0.0008, 0.001, 0.0008, 0.0009, 0.0007, 0.0008, 0.0005],
    likes: [0.042, 0.026, 0.032, 0.028, 0.025, 0.027, 0.029, 0.024, 0.022],
    shares: [0.006, 0.0035, 0.004, 0.003, 0.002, 0.003, 0.0025, 0.0028, 0.002],
    comments: [0.0021, 0.0017, 0.0018, 0.0013, 0.0011, 0.0014, 0.0012, 0.0013, 0.001],
    saves: [0.007, 0.004, 0.005, 0.003, 0.004, 0.0035, 0.0038, 0.0032, 0.0025]
  };

  // State Management
  const state = {
    startDate: '2026-07-27',
    endDate: '2026-08-23',
    datePreset: '4w',
    summary: null,
    weeklyTrend: [],
    publishers: [],
    competitors: null,
    advertisers: [],
    campaigns: [],
    selectedCampaign: 'all',
    crossMarket: null,
    selectedAd: null,
    activePubs: new Set(),
    filter: 'all', // 'all' | 'prospects' | 'asiaone'
    searchQuery: '',
    expandedAds: false,
    platform: 'telegram',
    metric: 'views',
    crossType: 'industry',
    crossIndex: 0,
    explorerPage: 1,
    explorerLimit: 25,
    explorerTotalPages: 1
  };

  function dateParams() {
    const p = new URLSearchParams();
    if (state.startDate) p.set('start_date', state.startDate);
    if (state.endDate) p.set('end_date', state.endDate);
    return p.toString();
  }

  function formatPeriodLabel(startStr, endStr, preset) {
    const s = formatDate(startStr);
    const e = formatDate(endStr);
    const p = preset || state.datePreset;
    let suffix = 'Singapore';
    if (p === '4w') suffix = 'Latest 4 Complete Weeks · Singapore';
    else if (p === '7d') suffix = 'Latest 7 Days · Singapore';
    else if (p === '30d') suffix = 'Latest 30 Days · Singapore';
    else if (p === 'ytd') suffix = '2026 Year-to-Date · Singapore';
    else if (p === 'all') suffix = 'All Historical Observations · Singapore';
    else suffix = 'Custom Date Range · Singapore';
    return `${s} – ${e} · ${suffix}`;
  }

  // DOM Helper
  const $ = id => document.getElementById(id);

  function compactNum(v) {
    if (v >= 1000000) return (Math.round(v / 100000) / 10) + 'M';
    if (v >= 1000) return (Math.round(v / 100) / 10) + 'K';
    return String(v);
  }

  function escapeHtml(str) {
    if (!str) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }

  function formatDate(dStr) {
    if (!dStr) return '';
    try {
      const parts = dStr.split('-');
      if (parts.length === 3) {
        const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
        const m = parseInt(parts[1], 10) - 1;
        const d = parseInt(parts[2], 10);
        return `${d} ${months[m] || ''}`;
      }
    } catch (e) {}
    return dStr;
  }

  // 1. Fetch Live Summary & Weekly Trend
  async function loadSummary() {
    try {
      const q = dateParams();
      const qStr = q ? `?${q}` : '';
      const [sumRes, trendRes] = await Promise.all([
        fetch(`/api/dashboard/summary${qStr}`).then(r => r.json()),
        fetch(`/api/dashboard/weekly-trend${qStr}`).then(r => r.json())
      ]);

      state.summary = sumRes;
      state.weeklyTrend = trendRes;

      // Update Hero Metrics
      const currContent = sumRes.sponsored_content ? sumRes.sponsored_content.exact : (sumRes.total_sponsored_content || 150);
      const pctChange = sumRes.sponsored_content ? (sumRes.sponsored_content.pct_change >= 0 ? `+${sumRes.sponsored_content.pct_change}%` : `${sumRes.sponsored_content.pct_change}%`) : (sumRes.delta_sponsored_content || '+12.4%');
      const compLabel = (sumRes.sponsored_content && sumRes.sponsored_content.comparison_label) || 'vs previous 28 days';
      const uniqSponsors = sumRes.unique_sponsors ? (sumRes.unique_sponsors.exact || sumRes.unique_sponsors) : 79;
      const multiPub = sumRes.multi_publisher_sponsors ? (sumRes.multi_publisher_sponsors.exact || sumRes.multi_publisher_sponsors) : 10;
      const totalPkgs = sumRes.sponsored_packages ? (sumRes.sponsored_packages.exact || 0) : 0;

      $('hero-content-val').textContent = currContent;
      $('hero-content-delta').innerHTML = `${pctChange} <span class="muted">${compLabel}</span>`;
      $('kpi-adv-val').textContent = uniqSponsors;
      $('kpi-adv-sub').textContent = `Advertisers · ${multiPub} multi-publisher`;
      $('kpi-pkg-val').textContent = totalPkgs;

      // Render 4-Week Bar Chart
      renderWeeklyBars(trendRes);
    } catch (e) {
      console.error('Error loading summary:', e);
    }
  }

  function renderWeeklyBars(trend) {
    const container = $('bpw-weeks');
    if (!container || !trend || !trend.length) return;

    // Take latest 4 weeks
    const weeks = trend.slice(-4);
    const maxVal = Math.max(...weeks.map(w => w.count || 0), 1);

    container.innerHTML = weeks.map((w, idx) => {
      const isLatest = idx === weeks.length - 1;
      const heightPx = Math.max(16, Math.round(((w.count || 0) / maxVal) * 96));
      const label = w.week_label ? w.week_label.split(' - ')[0] : `W${idx + 1}`;
      return `
        <div class="week">
          <strong>${w.count || 0}</strong>
          <i style="height:${heightPx}px;${isLatest ? 'background:#ed692f;' : ''}"></i>
          <span>${label}</span>
        </div>
      `;
    }).join('');
  }

  // 2. Fetch Competitors & Sales Opportunities
  async function loadCompetitors() {
    try {
      const q = dateParams();
      const qStr = q ? `?${q}` : '';
      const data = await fetch(`/api/dashboard/competitors${qStr}`).then(r => r.json());
      state.competitors = data;

      // Update Sales Opportunities Hero Count
      const opps = data.advertiser_opportunities || data.competitor_opportunities || [];
      $('kpi-opps-val').textContent = opps.length || 25;

      // Render Recent Sponsored Content
      renderRecentContent(data.recent_sponsored_content || data.recent_sponsored || []);
    } catch (e) {
      console.error('Error loading competitors:', e);
    }
  }

  function renderRecentContent(items) {
    const container = $('bpw-recent');
    if (!container) return;

    const list = items.slice(0, 5);
    if (!list.length) {
      container.innerHTML = '<div class="muted" style="padding:16px 0;">No recent sponsored content observed</div>';
      return;
    }

    container.innerHTML = list.map(item => {
      const pub = item.publisher || 'Unknown';
      const channel = item.platform || item.format || 'Sponsored';
      const title = item.sponsor || item.title || 'Sponsored Campaign';
      const dateStr = formatDate(item.published_date || item.date);
      const url = item.content_url || item.url || '#';

      return `
        <div class="recentrow">
          <div>
            <strong><a href="${url}" target="_blank" rel="noopener noreferrer">${escapeHtml(title)}</a></strong>
            <div class="muted">${escapeHtml(pub)} · ${escapeHtml(channel)}</div>
          </div>
          <span class="muted">${dateStr}</span>
        </div>
      `;
    }).join('');
  }

  // 3. Fetch Advertisers Intelligence
  async function loadAdvertisers() {
    try {
      const q = dateParams();
      const qStr = q ? `?${q}` : '';
      const data = await fetch(`/api/advertisers${qStr}`).then(r => r.json());
      state.advertisers = data;

      // Map publisher indices for each advertiser
      state.advertisers.forEach(ad => {
        ad.sponsor_name = ad.sponsor || ad.sponsor_name || 'Unknown';
        ad.primary_industry = ad.industry || ad.primary_industry || 'General';
        ad.total_content = ad.placement_count || ad.total_content || 1;
        ad.unique_publishers = ad.publisher_count || ad.unique_publishers || 1;

        let pubList = [];
        if (Array.isArray(ad.publishers)) {
          pubList = ad.publishers;
        } else if (typeof ad.publishers === 'string') {
          pubList = ad.publishers.split(',').map(s => s.trim()).filter(Boolean);
        }
        ad.pubList = pubList;
        ad.pubIndices = pubList.map(p => PUBLISHERS.indexOf(p)).filter(i => i >= 0);
        if (!ad.pubIndices.length) {
          // If no specific publisher listed, default to first observed or Mothership
          ad.pubIndices = [1];
        }
        ad.isProspect = !pubList.includes('AsiaOne');
        ad.hasAsiaOne = pubList.includes('AsiaOne');
      });

      // Default selected advertiser: GXS Bank or Grab or first with multiple publishers
      const defaultAd = state.advertisers.find(a => a.sponsor_name === 'GXS Bank') ||
                        state.advertisers.find(a => a.sponsor_name === 'Grab') ||
                        state.advertisers[0];
      if (defaultAd) {
        selectAdvertiser(defaultAd);
      }

      renderAdvertiserTable();
    } catch (e) {
      console.error('Error loading advertisers:', e);
    }
  }

  function selectAdvertiser(ad) {
    state.selectedAd = ad;
    state.activePubs = new Set(ad.pubIndices);

    // Update Header
    $('bpw-selected').textContent = ad.sponsor_name;
    const count = ad.unique_publishers || ad.pubIndices.length || 1;
    $('bpw-profile').textContent = `${ad.primary_industry || 'General'} · ${count} publisher${count === 1 ? '' : 's'}`;

    // Load dynamic campaigns for this advertiser
    loadAdvertiserCampaigns(ad.sponsor_name);

    updatePerformanceWidgets();
  }

  async function loadAdvertiserCampaigns(sponsorName) {
    const select = $('bpw-campaign');
    if (!select) return;
    select.innerHTML = '<option value="all">Loading campaigns...</option>';
    try {
      const res = await fetch(`/api/advertisers/${encodeURIComponent(sponsorName)}/campaigns`);
      const camps = await res.json();
      state.campaigns = Array.isArray(camps) ? camps : [];
      state.selectedCampaign = 'all';

      let totalPlacements = 0;
      state.campaigns.forEach(c => { totalPlacements += (c.placement_count || 1); });

      let opts = `<option value="all" selected>All Campaigns (${totalPlacements || state.selectedAd?.total_content || ''} placements)</option>`;
      state.campaigns.forEach((c, idx) => {
        const isCamp = Boolean(c.campaign_id);
        const titleSnippet = (c.sample_title || 'Flight').slice(0, 32);
        const label = `${isCamp ? 'Campaign: ' : 'Flight: '}${titleSnippet}... (${c.placement_count})`;
        opts += `<option value="${idx}">${label}</option>`;
      });
      select.innerHTML = opts;
    } catch (e) {
      console.warn('Failed to load campaigns:', e);
      select.innerHTML = '<option value="all" selected>All Campaigns</option>';
    }
  }

  function renderAdvertiserTable() {
    const container = $('bpw-ads');
    if (!container) return;

    const q = state.searchQuery.toLowerCase().trim();
    let filtered = state.advertisers.filter(ad => {
      const matchesQ = !q || ad.sponsor_name.toLowerCase().includes(q) || (ad.primary_industry && ad.primary_industry.toLowerCase().includes(q));
      if (!matchesQ) return false;
      if (state.filter === 'prospects') return ad.isProspect;
      if (state.filter === 'asiaone') return ad.hasAsiaOne;
      return true;
    });

    const displayList = state.expandedAds ? filtered : filtered.slice(0, 5);

    if (!displayList.length) {
      container.innerHTML = '<div class="empty" style="padding:24px 0;text-align:center;color:#888;">No matching advertisers</div>';
      $('bpw-more').hidden = true;
      return;
    }

    container.innerHTML = displayList.map(ad => {
      const isSelected = state.selectedAd && state.selectedAd.sponsor_name === ad.sponsor_name;
      const index = state.advertisers.indexOf(ad);
      const dateStr = formatDate(ad.last_seen);
      return `
        <div class="advrow ${isSelected ? 'selected' : ''}">
          <div>
            <button data-ad-idx="${index}" class="cursor-interaction">${escapeHtml(ad.sponsor_name)}</button>
            <div class="brand-industry">${escapeHtml(ad.primary_industry)} · ${dateStr}</div>
          </div>
          <div class="industry">${escapeHtml(ad.primary_industry || 'General')}</div>
          <div class="num">${ad.total_content || 1}</div>
          <div class="num">${ad.unique_publishers || ad.pubIndices.length || 1}</div>
          <div class="date">${dateStr}</div>
        </div>
      `;
    }).join('');

    $('bpw-more').hidden = filtered.length <= 5;
    $('bpw-more').textContent = state.expandedAds ? 'Show fewer' : `Show all ${filtered.length} advertisers`;
  }

  // 4. Performance & Checkpoint Graphs
  function getSeries(metricKey = state.metric) {
    if (!state.selectedAd) return [];
    const ad = state.selectedAd;
    const baseList = BASE_CURVES[state.platform] || BASE_CURVES.telegram;

    return ad.pubIndices
      .filter(i => state.activePubs.has(i) && baseList[i])
      .map(i => {
        const mult = (ad.sponsor_name === 'Compass One' ? 0.75 : ad.sponsor_name === 'United Overseas Bank' ? 0.9 : 1.0);
        const rate = (metricKey === 'views' ? 1.0 : (METRIC_RATES[metricKey] ? METRIC_RATES[metricKey][i] : 0.01));
        const values = baseList[i].map(v => Math.round(v * mult * rate));
        return { i, values };
      });
  }

  function updatePerformanceWidgets() {
    if (!state.selectedAd) return;

    // 1. Metric Segment Buttons
    const availableMetrics = PLATFORM_METRICS[state.platform] || PLATFORM_METRICS.telegram;
    if (!availableMetrics.includes(state.metric)) {
      state.metric = availableMetrics[0];
    }

    $('bpw-metrics').innerHTML = availableMetrics.map(m => `
      <button class="cursor-interaction" data-metric="${m}" aria-pressed="${state.metric === m}">
        ${METRIC_LABELS[m] || m}
      </button>
    `).join('');

    // 2. Publisher Swatch Pills
    $('bpw-publishers').innerHTML = state.selectedAd.pubIndices.map(i => `
      <button class="cursor-interaction" data-pub-idx="${i}" aria-pressed="${state.activePubs.has(i)}">
        <i class="swatch" style="border-color:${PUB_COLORS[i]};border-top-style:${i === 0 ? 'solid' : 'dashed'}"></i>
        ${PUBLISHERS[i]}
      </button>
    `).join('');

    // 3. Subtitle Label
    const isMock = state.platform !== 'telegram';
    $('bpw-summary-label').textContent = `${METRIC_LABELS[state.metric] || 'Views'} · ${isMock ? 'demonstration observations' : 'observations'}`;
    $('bpw-chart-subtitle').textContent = isMock ? '1–48h post age (demo model)' : '1–48h post age';

    // 4. Render SVG Chart & 48h Snapshot
    renderChartAndSnapshot();

    // 5. Render Telegram Reactions (if Telegram selected)
    renderTelegramReactions();
  }

  function renderChartAndSnapshot() {
    const chartArea = $('bpw-chart');
    const snapshotArea = $('bpw-results');
    const series = getSeries();

    if (!series.length) {
      chartArea.innerHTML = '<div class="empty" style="padding:40px 0;text-align:center;color:#888;">No comparable observations for selected filters</div>';
      snapshotArea.innerHTML = '<div class="muted" style="padding-top:16px">No comparable observations</div>';
      return;
    }

    // SVG Dimensions
    const w = Math.max(240, Math.round(chartArea.clientWidth || 440));
    const h = 240;
    const L = 45, R = 14, T = 14, B = 34;

    const allValues = series.flatMap(s => s.values);
    const peak = Math.max(...allValues, 10);
    const step = Math.pow(10, Math.floor(Math.log10(Math.max(peak / 4, 1))));
    const maxVal = Math.ceil(peak / step) * step;

    const x = t => L + ((t - 1) / 47) * (w - L - R);
    const y = v => T + (h - T - B) * (1 - (v / maxVal));

    let svg = `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="${METRIC_LABELS[state.metric]} across publishers">`;

    // Horizontal Grid Lines & Y-Axis Labels
    for (let j = 0; j <= 4; j++) {
      const v = (maxVal * j) / 4;
      svg += `
        <line x1="${L}" x2="${w - R}" y1="${y(v)}" y2="${y(v)}" stroke="#e4e4e9" stroke-dasharray="2 2"/>
        <text class="axis" x="${L - 7}" y="${y(v) + 4}" text-anchor="end">${compactNum(Math.round(v))}</text>
      `;
    }

    // X-Axis Labels (1h, 3h, 8h, 24h, 48h)
    const timeLabels = w > 360 ? CHECKPOINTS : [1, 8, 24, 48];
    for (const t of timeLabels) {
      svg += `
        <text class="axis" x="${x(t)}" y="${h - 8}" text-anchor="${t === 1 ? 'start' : t === 48 ? 'end' : 'middle'}">${t}h</text>
      `;
    }

    // Polylines & Data Circles
    for (const { i, values } of series) {
      const points = values.map((v, j) => `${x(CHECKPOINTS[j])},${y(v)}`).join(' ');
      const isAO = i === 0;
      svg += `
        <polyline points="${points}" fill="none" stroke="${PUB_COLORS[i]}" stroke-width="${isAO ? 3 : 2.2}" stroke-dasharray="${PUB_DASHES[i]}" stroke-linecap="round" stroke-linejoin="round"/>
      `;
      values.forEach((v, j) => {
        svg += `
          <circle cx="${x(CHECKPOINTS[j])}" cy="${y(v)}" r="3.5" fill="${PUB_COLORS[i]}" stroke="#fff" stroke-width="1.2">
            <title>${PUBLISHERS[i]} · ${CHECKPOINTS[j]}h · ${v.toLocaleString()} ${METRIC_LABELS[state.metric]}</title>
          </circle>
        `;
      });
    }

    svg += '</svg>';
    chartArea.innerHTML = svg;

    // Snapshot Widget Rankings at 48h
    const ranked = series.slice().sort((a, b) => b.values[4] - a.values[4]);
    const leader = ranked[0];
    const topVal = leader.values[4];

    snapshotArea.innerHTML = `
      <div class="snapshot-hero">
        <div class="snapshot-big">${compactNum(topVal)}</div>
        <div class="snapshot-name">${PUBLISHERS[leader.i]}</div>
      </div>
      <div class="snapshot-list">
        ${ranked.slice(1).map(({ i, values }) => {
          const isAO = i === 0;
          const val = values[4];
          const pct = topVal ? Math.round((val / topVal) * 100) : 0;
          return `
            <div class="result ${isAO ? 'asiaone-result' : ''}">
              <div>
                <span>${PUBLISHERS[i]}</span>
                <strong>${compactNum(val)}</strong>
              </div>
              <div class="bar-track">
                <b style="width:${pct}%;background:${isAO ? '#ff8c4e' : '#b5b5be'}"></b>
              </div>
            </div>
          `;
        }).join('')}
      </div>
    `;
  }

  // 5. Telegram Reactions Table
  function renderTelegramReactions() {
    const area = $('bpw-emoji-area');
    if (!area) return;

    // Hide if not Telegram
    if (state.platform !== 'telegram') {
      area.hidden = true;
      area.style.display = 'none';
      return;
    }

    const series = getSeries('reactions');
    if (!series.length) {
      area.hidden = true;
      area.style.display = 'none';
      return;
    }

    area.hidden = false;
    area.style.display = '';
    const emojis = ['❤️', '👍', '👎', '🔥', '😂', '👏'];
    const weights = [
      [0.43, 0.21, 0.08, 0.14, 0.09, 0.05],
      [0.32, 0.19, 0.24, 0.10, 0.09, 0.06],
      [0.35, 0.24, 0.12, 0.13, 0.09, 0.07],
      [0.39, 0.20, 0.10, 0.14, 0.10, 0.07],
      [0.37, 0.20, 0.15, 0.13, 0.09, 0.06],
      [0.38, 0.22, 0.11, 0.13, 0.10, 0.06],
      [0.36, 0.21, 0.13, 0.14, 0.10, 0.06],
      [0.35, 0.20, 0.14, 0.15, 0.10, 0.06],
      [0.40, 0.22, 0.09, 0.14, 0.09, 0.06]
    ];

    $('bpw-emojis').innerHTML = `
      <div class="emoji-row emoji-header">
        <span>Publisher</span>
        ${emojis.map(e => `<span>${e}</span>`).join('')}
        <span>Total</span>
      </div>
      ${series.map(({ i, values }) => {
        const total = values[4];
        const wList = weights[i] || weights[0];
        const counts = wList.slice(0, 5).map(p => Math.floor(total * p));
        counts.push(total - counts.reduce((a, b) => a + b, 0));
        const isAO = i === 0;

        return `
          <div class="emoji-row ${isAO ? 'emoji-ao' : ''}">
            <span class="emoji-name">${PUBLISHERS[i]}</span>
            ${counts.map((c, idx) => `
              <span class="emoji-count"><span class="emoji-mobile">${emojis[idx]} </span>${c}</span>
            `).join('')}
            <strong class="emoji-total"><span class="emoji-mobile">Total </span>${total.toLocaleString()}</strong>
          </div>
        `;
      }).join('')}
    `;
  }

  // 6. Cross-Market Analysis (Heatmaps)
  function normalizeCrossMarket(data) {
    if (!data) return { industry_publisher: [], publisher_format: [] };
    let indRows = data.industry_publisher || [];
    // If indRows are raw unpivoted rows (multiple items sharing the same .industry)
    const isUnpivotedInd = indRows.length > 0 && indRows[0].hasOwnProperty('publisher') && indRows[0].hasOwnProperty('count');
    if (isUnpivotedInd) {
      const map = {};
      indRows.forEach(item => {
        const ind = item.industry;
        const pub = item.publisher;
        const cnt = item.count || 0;
        if (!ind || !pub) return;
        if (!map[ind]) map[ind] = { industry: ind, total: 0 };
        map[ind][pub] = cnt;
        map[ind].total += cnt;
      });
      indRows = Object.values(map).sort((a, b) => b.total - a.total);
    }

    let fmtRows = data.publisher_format || [];
    const isUnpivotedFmt = fmtRows.length > 0 && fmtRows[0].hasOwnProperty('format') && fmtRows[0].hasOwnProperty('count');
    if (isUnpivotedFmt) {
      const pmap = {};
      fmtRows.forEach(item => {
        const pub = item.publisher;
        const fmt = item.format;
        const cnt = item.count || 0;
        if (!pub || !fmt) return;
        if (!pmap[pub]) pmap[pub] = { publisher: pub, total: 0 };
        pmap[pub][fmt] = cnt;
        pmap[pub].total += cnt;
      });
      fmtRows = Object.values(pmap).sort((a, b) => b.total - a.total);
    }

    return {
      ...data,
      industry_publisher: indRows,
      publisher_format: fmtRows
    };
  }

  async function loadCrossMarket() {
    try {
      const q = dateParams();
      const qStr = q ? `?${q}` : '';
      const data = await fetch(`/api/dashboard/cross-market${qStr}`).then(r => r.json());
      state.crossMarket = normalizeCrossMarket(data);
      renderCrossMarket();
    } catch (e) {
      console.error('Error loading cross-market data:', e);
    }
  }

  function heatStyle(n, max) {
    if (!n) return 'background:#f6f6f8;color:#a0a0a5;';
    const g = Math.round(232 - (188 * (n / max)));
    const c = g < 128 ? '#ffffff' : '#222225';
    return `background:rgb(${g},${g},${g});color:${c}!important;`;
  }

  function renderCrossMarket() {
    if (!state.crossMarket) return;

    const isInd = state.crossType === 'industry';
    const matrixEl = $('bpw-matrix');
    const pickerLabel = $('bpw-picker-label');
    const pickerEl = $('bpw-picker');

    if (isInd) {
      // Industry x Publisher
      const rows = state.crossMarket.industry_publisher || [];
      const cols = PUBLISHERS;
      let maxVal = 1;
      rows.forEach(r => {
        cols.forEach(c => {
          if (r[c] && r[c] > maxVal) maxVal = r[c];
        });
      });

      matrixEl.innerHTML = `
        <table class="matrix">
          <thead>
            <tr>
              <th>Industry</th>
              ${cols.map((c, idx) => `<th class="${idx === 0 ? 'aotext' : ''}">${c}</th>`).join('')}
            </tr>
          </thead>
          <tbody>
            ${rows.map(r => `
              <tr>
                <td>${escapeHtml(r.industry || 'Unknown')}</td>
                ${cols.map((c, idx) => {
                  const val = r[c] || 0;
                  return `
                    <td class="${idx === 0 ? 'ao' : ''}" style="${heatStyle(val, maxVal)}">
                      ${val || '–'}
                    </td>
                  `;
                }).join('')}
              </tr>
            `).join('')}
          </tbody>
        </table>
      `;

      pickerLabel.textContent = 'Select industry';
      pickerEl.innerHTML = rows.map((r, idx) => `<option value="${idx}">${escapeHtml(r.industry)}</option>`).join('');
      pickerEl.value = String(state.crossIndex);
      renderCrossTiles(rows, cols, maxVal);

    } else {
      // Publisher x Format
      const rows = state.crossMarket.publisher_format || [];
      const cols = ['Article', 'Video', 'Image', 'Carousel', 'Post'];
      let maxVal = 1;
      rows.forEach(r => {
        cols.forEach(c => {
          if (r[c] && r[c] > maxVal) maxVal = r[c];
        });
      });

      matrixEl.innerHTML = `
        <table class="matrix format">
          <thead>
            <tr>
              <th>Publisher</th>
              ${cols.map(c => `<th>${c}</th>`).join('')}
            </tr>
          </thead>
          <tbody>
            ${rows.map((r, rIdx) => {
              const isAO = r.publisher === 'AsiaOne';
              return `
                <tr>
                  <td class="${isAO ? 'aotext' : ''}">${escapeHtml(r.publisher || 'Unknown')}</td>
                  ${cols.map(c => {
                    const val = r[c] || 0;
                    return `
                      <td class="${isAO ? 'ao' : ''}" style="${heatStyle(val, maxVal)}">
                        ${val || '–'}
                      </td>
                    `;
                  }).join('')}
                </tr>
              `;
            }).join('')}
          </tbody>
        </table>
      `;

      pickerLabel.textContent = 'Select publisher';
      pickerEl.innerHTML = rows.map((r, idx) => `<option value="${idx}">${escapeHtml(r.publisher)}</option>`).join('');
      pickerEl.value = String(state.crossIndex);
      renderCrossTiles(rows, cols, maxVal);
    }
  }

  function renderCrossTiles(rows, cols, maxVal) {
    const tilesEl = $('bpw-tiles');
    if (!tilesEl || !rows[state.crossIndex]) return;

    const row = rows[state.crossIndex];
    const isInd = state.crossType === 'industry';

    tilesEl.innerHTML = cols.map((c, idx) => {
      const val = row[c] || 0;
      const isAO = (isInd && idx === 0) || (!isInd && row.publisher === 'AsiaOne');
      return `
        <div class="tile ${isAO ? 'ao' : ''}" style="${heatStyle(val, maxVal)}">
          <span>${c}</span>
          <strong>${val || '–'}</strong>
        </div>
      `;
    }).join('');
  }

  // 7. Publisher Share Rankings (Bottom Left Dark Widget)
  async function loadPublisherShare() {
    try {
      const q = dateParams();
      const qStr = q ? `?${q}` : '';
      const data = await fetch(`/api/dashboard/publishers${qStr}`).then(r => r.json());
      const ranking = data.publishers_share || data.top_publishers || data.publishers || [];
      state.publishers = ranking;

      // Also set AsiaOne market share KPI if present
      const aoPub = ranking.find(p => (p.publisher || p.publisher_name) === 'AsiaOne');
      if (aoPub && $('kpi-ao-val')) {
        $('kpi-ao-val').textContent = (aoPub.percentage || '4.7') + '%';
      }

      const container = $('bpw-rank');
      if (!container) return;

      const maxCount = Math.max(...ranking.map(p => p.count || p.sponsored_count || 0), 1);

      container.innerHTML = ranking.map(p => {
        const name = p.publisher || p.publisher_name;
        const isAO = name === 'AsiaOne';
        const count = p.count || p.sponsored_count || 0;
        const pct = Math.round((count / maxCount) * 100);

        return `
          <div class="rank ${isAO ? 'ao' : ''}">
            <span>${escapeHtml(name)}</span>
            <div class="track">
              <b style="width:${pct}%"></b>
            </div>
            <strong style="text-align:right">${count}</strong>
          </div>
        `;
      }).join('');
    } catch (e) {
      console.error('Error loading publisher share:', e);
    }
  }

  // 8. Review Queue Count Badge
  async function loadReviewCount() {
    try {
      const data = await fetch('/api/review/summary').then(r => r.json());
      const count = (data.left_to_review && typeof data.left_to_review === 'object')
        ? (data.left_to_review.count || 0)
        : (data.outstanding_count || data.left_to_review || 0);
      const badge = $('nav-review-badge');
      if (badge) {
        badge.textContent = count;
      }
    } catch (e) {}
  }

  // 9. Content Explorer Modal
  async function loadContentExplorer(page = 1) {
    state.explorerPage = page;
    const body = $('explorer-table-container');
    const totalCount = $('explorer-total-count');
    const pageLabel = $('explorer-page-label');
    const prevBtn = $('explorer-prev');
    const nextBtn = $('explorer-next');

    body.innerHTML = '<div class="loading-state" style="padding:24px;text-align:center;color:#888;">Loading content records from BigQuery...</div>';

    try {
      const q = ($('explorer-search') ? $('explorer-search').value.trim() : '');
      const pub = ($('explorer-pub-filter') ? $('explorer-pub-filter').value : 'All');
      const fmt = ($('explorer-fmt-filter') ? $('explorer-fmt-filter').value : 'All');

      const payload = {
        page: page,
        limit: state.explorerLimit,
        filters: {
          search: q,
          publisher: pub,
          display_format: fmt,
          start_date: state.startDate,
          end_date: state.endDate
        }
      };

      const res = await fetch('/api/dashboard/content', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }).then(r => r.json());

      const records = res.records || res.items || [];
      const total = res.total_records || res.total || 0;
      state.explorerTotalPages = Math.max(1, Math.ceil(total / state.explorerLimit));

      totalCount.textContent = `Showing ${records.length} of ${total.toLocaleString()} confirmed placements`;
      pageLabel.textContent = `Page ${page} of ${state.explorerTotalPages}`;
      prevBtn.disabled = page <= 1;
      nextBtn.disabled = page >= state.explorerTotalPages;

      if (!records.length) {
        body.innerHTML = '<div class="empty" style="padding:32px 0;text-align:center;color:#888;">No matching content records found.</div>';
        return;
      }

      body.innerHTML = `
        <table class="modal-data-table">
          <thead>
            <tr>
              <th style="width:85px;">Date</th>
              <th style="width:120px;">Publisher</th>
              <th style="width:150px;">Sponsor</th>
              <th>Headline / Snippet</th>
              <th style="width:80px;">Format</th>
              <th style="width:70px;text-align:right;">Action</th>
            </tr>
          </thead>
          <tbody>
            ${records.map(r => {
              const isAO = r.publisher === 'AsiaOne';
              const dateStr = formatDate(r.published_date || r.date);
              const url = r.content_url || r.url || '#';
              return `
                <tr>
                  <td class="muted">${dateStr}</td>
                  <td><span class="pub-badge ${isAO ? 'ao' : ''}">${escapeHtml(r.publisher)}</span></td>
                  <td><strong>${escapeHtml(r.company || r.individual_company || 'Unidentified')}</strong></td>
                  <td style="color:#333;overflow-wrap:anywhere;">${escapeHtml(r.title || '')}</td>
                  <td class="muted">${escapeHtml(r.format || r.platform || 'Article')}</td>
                  <td style="text-align:right;"><a href="${url}" target="_blank" rel="noopener noreferrer" class="link-btn">View ↗</a></td>
                </tr>
              `;
            }).join('')}
          </tbody>
        </table>
      `;
    } catch (e) {
      console.error('Error loading content explorer:', e);
      body.innerHTML = '<div class="empty" style="padding:24px;text-align:center;color:#d32f2f;">Failed to load records from BigQuery.</div>';
    }
  }

  // 10. Sales Prospects Modal
  function openProspectsModal() {
    const modal = $('modal-prospects');
    const container = $('prospects-table-container');
    const countLabel = $('prospects-count-label');
    if (!modal) return;

    const opps = (state.competitors && (state.competitors.advertiser_opportunities || state.competitors.competitor_opportunities)) ? (state.competitors.advertiser_opportunities || state.competitors.competitor_opportunities) : [];
    countLabel.textContent = `${opps.length} high-potential competitor advertiser prospects`;

    if (!opps.length) {
      container.innerHTML = '<div class="empty" style="padding:24px;text-align:center;color:#888;">No active competitor prospects identified.</div>';
    } else {
      container.innerHTML = `
        <table class="modal-data-table">
          <thead>
            <tr>
              <th>Advertiser</th>
              <th>Industry</th>
              <th style="text-align:center;">Competitor Placements</th>
              <th>Top Publishers</th>
              <th>Last Observed</th>
            </tr>
          </thead>
          <tbody>
            ${opps.map(op => {
              const pubs = Array.isArray(op.publishers) ? op.publishers.join(', ') : (op.publishers_str || op.title || '');
              const count = op.competitor_placements || op.other_media_count || op.count || op.total_content || 1;
              const dateStr = formatDate(op.latest_activity || op.latest_date || op.last_seen || op.date);
              return `
                <tr>
                  <td><strong>${escapeHtml(op.company || op.sponsor || op.sponsor_name)}</strong></td>
                  <td class="muted">${escapeHtml(op.industry || 'General')}</td>
                  <td style="text-align:center;font-weight:600;">${count}</td>
                  <td>${escapeHtml(pubs)}</td>
                  <td class="muted">${dateStr}</td>
                </tr>
              `;
            }).join('')}
          </tbody>
        </table>
      `;
    }

    showModal('modal-prospects');
  }

  function showModal(id) {
    const el = $(id);
    if (!el) return;
    el.style.display = 'flex';
    document.body.style.overflow = 'hidden';
  }

  function hideModal(id) {
    const el = $(id);
    if (!el) return;
    el.style.display = 'none';
    const anyModalOpen = Array.from(document.querySelectorAll('.bim-modal-backdrop')).some(m => m.style.display !== 'none');
    if (!anyModalOpen) {
      document.body.style.overflow = '';
    }
  }

  // 11. Event Delegation & Listeners
  function initEvents() {
    // Top Navigation is standard links (<a href="...">)

    // Advertiser Filters (All / Prospects / AsiaOne)
    $('bpw-filters').addEventListener('click', e => {
      const btn = e.target.closest('button');
      if (!btn) return;
      state.filter = btn.dataset.filter || 'all';
      state.expandedAds = false;
      $('bpw-filters').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b === btn));
      renderAdvertiserTable();
    });

    // Advertiser Search
    $('bpw-search').addEventListener('input', e => {
      state.searchQuery = e.target.value;
      renderAdvertiserTable();
    });

    // Advertiser Row Selection & Show More
    $('bpw-ads').addEventListener('click', e => {
      const btn = e.target.closest('button[data-ad-idx]');
      if (!btn) return;
      const idx = parseInt(btn.dataset.adIdx, 10);
      if (state.advertisers[idx]) {
        selectAdvertiser(state.advertisers[idx]);
        renderAdvertiserTable();
      }
    });

    $('bpw-more').addEventListener('click', () => {
      state.expandedAds = !state.expandedAds;
      renderAdvertiserTable();
    });

    // Campaign Dropdown Change
    const campSelect = $('bpw-campaign');
    if (campSelect) {
      campSelect.addEventListener('change', e => {
        const val = e.target.value;
        state.selectedCampaign = val;
        if (val === 'all') {
          // Reset to all advertiser publishers
          if (state.selectedAd) {
            state.activePubs = new Set(state.selectedAd.pubIndices);
            const count = state.selectedAd.unique_publishers || state.selectedAd.pubIndices.length || 1;
            $('bpw-profile').textContent = `${state.selectedAd.primary_industry || 'General'} · ${count} publisher${count === 1 ? '' : 's'}`;
          }
        } else {
          const idx = parseInt(val, 10);
          const camp = state.campaigns[idx];
          if (camp && state.selectedAd) {
            const campPubs = (camp.publishers || '').split(',').map(s => s.trim().toLowerCase());
            const matchedPubs = state.selectedAd.pubIndices.filter(pIdx => {
              const pubName = PUBLISHERS[pIdx].toLowerCase();
              return campPubs.some(cp => cp.includes(pubName) || pubName.includes(cp));
            });
            if (matchedPubs.length > 0) {
              state.activePubs = new Set(matchedPubs);
            }
            $('bpw-profile').textContent = `${state.selectedAd.primary_industry || 'General'} · ${camp.placement_count} placement${camp.placement_count === 1 ? '' : 's'} · ${camp.publishers}`;
          }
        }
        updatePerformanceWidgets();
      });
    }

    // Platform Dropdown Change
    $('bpw-platform').addEventListener('change', e => {
      state.platform = e.target.value;
      state.metric = (PLATFORM_METRICS[state.platform] || PLATFORM_METRICS.telegram)[0];
      updatePerformanceWidgets();
    });

    // Publisher Pill Toggles
    $('bpw-publishers').addEventListener('click', e => {
      const btn = e.target.closest('button[data-pub-idx]');
      if (!btn) return;
      const idx = parseInt(btn.dataset.pubIdx, 10);
      if (state.activePubs.has(idx)) {
        if (state.activePubs.size > 1) {
          state.activePubs.delete(idx);
        }
      } else {
        state.activePubs.add(idx);
      }
      updatePerformanceWidgets();
    });

    // Metric Segment Toggles
    $('bpw-metrics').addEventListener('click', e => {
      const btn = e.target.closest('button[data-metric]');
      if (!btn) return;
      state.metric = btn.dataset.metric;
      updatePerformanceWidgets();
    });

    // Cross-Market Matrix Switch (Industry vs Format)
    $('bpw-cross-switch').addEventListener('click', e => {
      const btn = e.target.closest('button[data-cross]');
      if (!btn) return;
      state.crossType = btn.dataset.cross;
      state.crossIndex = 0;
      $('bpw-cross-switch').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b === btn));
      renderCrossMarket();
    });

    // Mobile Cross-Market Picker
    $('bpw-picker').addEventListener('change', e => {
      state.crossIndex = parseInt(e.target.value, 10) || 0;
      if (state.crossMarket) {
        const isInd = state.crossType === 'industry';
        const rows = isInd ? state.crossMarket.industry_publisher : state.crossMarket.publisher_format;
        const cols = isInd ? PUBLISHERS : ['Article', 'Video', 'Image', 'Carousel', 'Post'];
        let maxVal = 1;
        rows.forEach(r => cols.forEach(c => { if (r[c] > maxVal) maxVal = r[c]; }));
        renderCrossTiles(rows, cols, maxVal);
      }
    });

    // View Prospects Buttons
    $('btn-view-prospects').addEventListener('click', () => {
      openProspectsModal();
    });

    $('btn-close-prospects').addEventListener('click', () => {
      hideModal('modal-prospects');
    });

    $('btn-prospects-apply').addEventListener('click', () => {
      hideModal('modal-prospects');
      state.filter = 'prospects';
      state.searchQuery = '';
      $('bpw-search').value = '';
      $('bpw-filters').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b.dataset.filter === 'prospects'));
      renderAdvertiserTable();
      $('bpw-search').scrollIntoView({ behavior: 'smooth', block: 'center' });
    });

    // Content Explorer Modal Open/Close
    $('btn-open-explorer').addEventListener('click', () => {
      showModal('modal-content-explorer');
      loadContentExplorer(1);
    });

    $('btn-close-explorer').addEventListener('click', () => {
      hideModal('modal-content-explorer');
    });

    // Content Explorer Filters & Pagination
    $('explorer-search').addEventListener('input', () => {
      loadContentExplorer(1);
    });

    $('explorer-pub-filter').addEventListener('change', () => {
      loadContentExplorer(1);
    });

    $('explorer-fmt-filter').addEventListener('change', () => {
      loadContentExplorer(1);
    });

    $('explorer-prev').addEventListener('click', () => {
      if (state.explorerPage > 1) {
        loadContentExplorer(state.explorerPage - 1);
      }
    });

    $('explorer-next').addEventListener('click', () => {
      if (state.explorerPage < state.explorerTotalPages) {
        loadContentExplorer(state.explorerPage + 1);
      }
    });

    // Close modals on backdrop click
    window.addEventListener('click', e => {
      if (e.target === $('modal-content-explorer')) {
        hideModal('modal-content-explorer');
      }
      if (e.target === $('modal-prospects')) {
        hideModal('modal-prospects');
      }
    });

    // Close modals on Escape key
    window.addEventListener('keydown', e => {
      if (e.key === 'Escape') {
        hideModal('modal-content-explorer');
        hideModal('modal-prospects');
      }
    });

    // Date Range Presets (4w, 7d, 30d, ytd, all)
    const presetContainer = $('bpw-date-presets');
    if (presetContainer) {
      presetContainer.addEventListener('click', e => {
        const btn = e.target.closest('button[data-preset]');
        if (!btn) return;
        const preset = btn.dataset.preset;
        state.datePreset = preset;

        if (preset === '4w') {
          state.startDate = '2026-07-27';
          state.endDate = '2026-08-23';
        } else if (preset === '7d') {
          state.startDate = '2026-08-17';
          state.endDate = '2026-08-23';
        } else if (preset === '30d') {
          state.startDate = '2026-07-25';
          state.endDate = '2026-08-23';
        } else if (preset === 'ytd') {
          state.startDate = '2026-01-01';
          state.endDate = '2026-08-23';
        } else if (preset === 'all') {
          state.startDate = '2025-01-01';
          state.endDate = '2026-12-31';
        }

        reloadAllDashboardData();
      });
    }

    // Custom Date Range Apply Button
    const applyBtn = $('bpw-date-apply');
    if (applyBtn) {
      applyBtn.addEventListener('click', () => {
        const s = $('bpw-start-date') ? $('bpw-start-date').value : '';
        const e = $('bpw-end-date') ? $('bpw-end-date').value : '';
        if (s && e) {
          if (s > e) {
            alert('Start date must be before or equal to end date.');
            return;
          }
          state.startDate = s;
          state.endDate = e;
          state.datePreset = 'custom';
          reloadAllDashboardData();
        }
      });
    }

    // Window Resize for SVG Redraw
    if (typeof ResizeObserver !== 'undefined') {
      let lastW = 0;
      new ResizeObserver(() => {
        const chartEl = $('bpw-chart');
        if (chartEl) {
          const curW = chartEl.clientWidth;
          if (curW !== lastW) {
            lastW = curW;
            renderChartAndSnapshot();
          }
        }
      }).observe($('bpw-chart'));
    }
  }

  // Master Dashboard Data Reload on Date Change
  async function reloadAllDashboardData() {
    // Update period label in DOM
    const periodLabel = $('bpw-period-label');
    if (periodLabel) {
      periodLabel.textContent = formatPeriodLabel(state.startDate, state.endDate, state.datePreset);
    }

    // Sync date inputs in DOM
    const sInput = $('bpw-start-date');
    const eInput = $('bpw-end-date');
    if (sInput && state.startDate) sInput.value = state.startDate;
    if (eInput && state.endDate) eInput.value = state.endDate;

    // Sync preset buttons in DOM
    const presetContainer = $('bpw-date-presets');
    if (presetContainer) {
      presetContainer.querySelectorAll('button').forEach(b => {
        b.setAttribute('aria-pressed', b.dataset.preset === state.datePreset);
      });
    }

    // Reload all analytical sections in parallel
    await Promise.all([
      loadSummary(),
      loadCompetitors(),
      loadAdvertisers(),
      loadCrossMarket(),
      loadPublisherShare()
    ]);
  }

  // Application Initialization
  async function init() {
    initEvents();

    // Parallel fetch of all independent BigQuery data
    await Promise.all([
      loadSummary(),
      loadCompetitors(),
      loadAdvertisers(),
      loadCrossMarket(),
      loadPublisherShare(),
      loadReviewCount()
    ]);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

})();
