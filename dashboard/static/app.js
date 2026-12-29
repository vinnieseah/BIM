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

  // State Management
  const state = {
    startDate: '',
    endDate: '',
    datePreset: 'all',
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
    telegramData: null,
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
    const p = preset || state.datePreset;
    if (p === 'all' || (!startStr && !endStr)) {
      return 'All Historical Observations · Singapore';
    }
    const s = formatDate(startStr);
    const e = formatDate(endStr);
    let suffix = 'Singapore';
    if (p === '4w') suffix = 'Latest 4 Complete Weeks · Singapore';
    else if (p === '7d') suffix = 'Latest 7 Days · Singapore';
    else if (p === '30d') suffix = 'Latest 30 Days · Singapore';
    else if (p === 'ytd') suffix = '2026 Year-to-Date · Singapore';
    else suffix = 'Custom Date Range · Singapore';
    return `${s} – ${e} · ${suffix}`;
  }

  function computePresetDates(preset) {
    if (preset === 'all') {
      return { start: '', end: '' };
    }
    let refDate = new Date();
    if (state.summary && state.summary.sponsored_content && state.summary.sponsored_content.latest_date) {
      const parsed = new Date(state.summary.sponsored_content.latest_date + 'T00:00:00');
      if (!isNaN(parsed.getTime())) refDate = parsed;
    }
    const pad = n => String(n).padStart(2, '0');
    const toISO = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

    if (preset === '7d') {
      const start = new Date(refDate);
      start.setDate(start.getDate() - 6);
      return { start: toISO(start), end: toISO(refDate) };
    } else if (preset === '30d') {
      const start = new Date(refDate);
      start.setDate(start.getDate() - 29);
      return { start: toISO(start), end: toISO(refDate) };
    } else if (preset === '4w') {
      const start = new Date(refDate);
      start.setDate(start.getDate() - 27);
      return { start: toISO(start), end: toISO(refDate) };
    } else if (preset === 'ytd') {
      const start = new Date(refDate.getFullYear(), 0, 1);
      return { start: toISO(start), end: toISO(refDate) };
    }
    return { start: '', end: '' };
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
      const currContent = sumRes.sponsored_content ? sumRes.sponsored_content.exact : (sumRes.total_sponsored_content || 0);
      const pctChange = sumRes.sponsored_content ? (sumRes.sponsored_content.pct_change >= 0 ? `+${sumRes.sponsored_content.pct_change}%` : `${sumRes.sponsored_content.pct_change}%`) : (sumRes.delta_sponsored_content || '0%');
      const compLabel = (sumRes.sponsored_content && sumRes.sponsored_content.comparison_label) || 'all-time total';
      const uniqSponsors = sumRes.unique_sponsors ? (sumRes.unique_sponsors.exact || sumRes.unique_sponsors) : 0;
      const multiPub = sumRes.multi_publisher_sponsors ? (sumRes.multi_publisher_sponsors.exact || sumRes.multi_publisher_sponsors) : 0;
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
      const totalOpps = (data.total_opportunities_count !== undefined) ? data.total_opportunities_count : opps.length;
      $('kpi-opps-val').textContent = Number(totalOpps).toLocaleString();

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

  function updateRecentContentForAdvertiser(sponsorName) {
    if (!state.competitors) return;
    const allRecent = state.competitors.recent_sponsored_content || state.competitors.recent_sponsored || [];
    if (!sponsorName || sponsorName === 'All') {
      renderRecentContent(allRecent);
      return;
    }
    const sLow = sponsorName.toLowerCase();
    const filtered = allRecent.filter(it => {
      const sp = (it.sponsor || it.company || it.sponsor_name || '').toLowerCase();
      return sp.includes(sLow) || sLow.includes(sp);
    });
    if (filtered.length > 0) {
      renderRecentContent(filtered);
    } else {
      renderRecentContent(allRecent);
    }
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

    // Update recent content for selected advertiser
    updateRecentContentForAdvertiser(ad.sponsor_name);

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

  // 4. Performance & Checkpoint Graphs (Strict BigQuery Telemetry)
  async function fetchTelegramPerformance() {
    if (state.telegramData) return state.telegramData;
    try {
      const res = await fetch('/api/dashboard/telegram-performance');
      const data = await res.json();
      state.telegramData = data;
      return data;
    } catch (e) {
      console.warn('Failed to fetch telegram performance:', e);
      return null;
    }
  }

  async function fetchSocialPerformance(platform) {
    if (!state.socialData) state.socialData = {};
    if (state.socialData[platform]) return state.socialData[platform];
    try {
      const res = await fetch(`/api/dashboard/social-performance?platform=${encodeURIComponent(platform)}`);
      const data = await res.json();
      state.socialData[platform] = data;
      return data;
    } catch (e) {
      console.warn('Failed to fetch social performance:', e);
      return null;
    }
  }

  async function updatePerformanceWidgets() {
    if (!state.selectedAd) return;

    const platform = state.platform;
    const isSocial = (platform === 'instagram' || platform === 'tiktok' || platform === 'facebook');
    const isWebsite = (platform === 'website');

    // 1. Metric Segment Buttons & Subtitles
    if (isSocial) {
      const platName = platform.charAt(0).toUpperCase() + platform.slice(1);
      const availableMetrics = PLATFORM_METRICS[platform] || ['views', 'likes', 'comments'];
      if (!availableMetrics.includes(state.metric)) {
        state.metric = availableMetrics[0];
      }

      $('bpw-metrics').innerHTML = availableMetrics.map(m => `
        <button class="cursor-interaction" data-metric="${m}" aria-pressed="${state.metric === m}">
          ${METRIC_LABELS[m] || m}
        </button>
      `).join('');

      $('bpw-publishers').innerHTML = state.selectedAd.pubIndices.map(i => `
        <button class="cursor-interaction" data-pub-idx="${i}" aria-pressed="${state.activePubs.has(i)}">
          <i class="swatch" style="border-color:${PUB_COLORS[i]};border-top-style:${i === 0 ? 'solid' : 'dashed'}"></i>
          ${PUBLISHERS[i]}
        </button>
      `).join('');

      $('bpw-summary-label').textContent = `${platName} · ${METRIC_LABELS[state.metric] || 'Views'} Observations`;
      $('bpw-chart-subtitle').textContent = `Strict telemetry from raw_ingestion.social_metrics (${platName})`;

      const socData = await fetchSocialPerformance(platform);
      renderSocialChartAndSnapshot(socData, platform);
      renderSocialBreakdown(socData, platform);
      return;
    }

    if (isWebsite) {
      $('bpw-metrics').innerHTML = `
        <button class="cursor-interaction" aria-pressed="true">Placements</button>
        <button class="cursor-interaction" aria-pressed="false">Disclosure</button>
        <button class="cursor-interaction" aria-pressed="false">Campaigns</button>
      `;
      $('bpw-publishers').innerHTML = state.selectedAd.pubIndices.map(i => `
        <button class="cursor-interaction" data-pub-idx="${i}" aria-pressed="${state.activePubs.has(i)}">
          <i class="swatch" style="border-color:${PUB_COLORS[i]};border-top-style:${i === 0 ? 'solid' : 'dashed'}"></i>
          ${PUBLISHERS[i]}
        </button>
      `).join('');
      $('bpw-summary-label').textContent = 'Website Content · 9 Canonical Publishers';
      $('bpw-chart-subtitle').textContent = 'Daily Apify Tasks · 01:00 SGT';
      renderWebsiteInfo();
      renderTelegramReactions(null);
      return;
    }

    // Telegram Platform
    const availableMetrics = ['views', 'reactions', 'forwards'];
    if (!availableMetrics.includes(state.metric)) {
      state.metric = 'views';
    }

    $('bpw-metrics').innerHTML = availableMetrics.map(m => `
      <button class="cursor-interaction" data-metric="${m}" aria-pressed="${state.metric === m}">
        ${METRIC_LABELS[m] || m}
      </button>
    `).join('');

    $('bpw-publishers').innerHTML = state.selectedAd.pubIndices.map(i => `
      <button class="cursor-interaction" data-pub-idx="${i}" aria-pressed="${state.activePubs.has(i)}">
        <i class="swatch" style="border-color:${PUB_COLORS[i]};border-top-style:${i === 0 ? 'solid' : 'dashed'}"></i>
        ${PUBLISHERS[i]}
      </button>
    `).join('');

    $('bpw-summary-label').textContent = `${METRIC_LABELS[state.metric] || 'Views'} · Verified Telegram Observations`;
    $('bpw-chart-subtitle').textContent = 'Strict telemetry from raw_ingestion.telegram_metrics';

    const tgData = await fetchTelegramPerformance();
    renderTelegramChartAndSnapshot(tgData);
    renderTelegramReactions(tgData);
  }

  function renderSocialChartAndSnapshot(socData, platform) {
    const chartArea = $('bpw-chart');
    const snapshotArea = $('bpw-results');

    if (!socData || socData.status === 'SUSPENDED' || !socData.publisher_metrics || !socData.publisher_metrics.length) {
      const platName = platform ? platform.charAt(0).toUpperCase() + platform.slice(1) : 'Social Media';
      chartArea.innerHTML = `
        <div class="apple-empty-state" style="padding: 48px 24px; text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; min-height: 240px;">
          <div style="width: 48px; height: 48px; border-radius: 24px; background: rgba(0, 122, 255, 0.08); display: flex; align-items: center; justify-content: center; margin-bottom: 16px; color: #007aff;">
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <rect x="2" y="2" width="20" height="20" rx="5" ry="5"></rect>
              <path d="M16 11.37A4 4 0 1 1 12.63 8 4 4 0 0 1 16 11.37z"></path>
              <line x1="17.5" y1="6.5" x2="17.51" y2="6.5"></line>
            </svg>
          </div>
          <h4 style="margin: 0 0 8px 0; font-size: 16px; font-weight: 600; color: var(--text, #1c1c1e); letter-spacing: -0.01em;">${escapeHtml(platName)} Tracking Suspended</h4>
          <p style="margin: 0 0 16px 0; font-size: 13px; color: var(--muted, #8e8e93); max-width: 320px; line-height: 1.4;">Stage 7 social media integration is pending approval. Active dashboard telemetry monitors Website and Telegram.</p>
          <span style="display: inline-block; padding: 4px 10px; border-radius: 12px; background: rgba(142, 142, 147, 0.12); font-size: 11px; font-weight: 600; color: var(--muted, #636366); text-transform: uppercase; letter-spacing: 0.04em;">Stage 6 Production</span>
        </div>
      `;
      snapshotArea.innerHTML = `<div class="muted" style="padding-top:16px;font-size:12px;text-align:center;">${escapeHtml(platName)} active tracking paused</div>`;
      return;
    }

    const metricKey = state.metric;
    const valKey = metricKey === 'views' ? 'avg_views' :
                   metricKey === 'likes' ? 'avg_likes' :
                   metricKey === 'comments' ? 'avg_comments' :
                   metricKey === 'shares' ? 'avg_shares' :
                   metricKey === 'saves' ? 'avg_saves' :
                   metricKey === 'reactions' ? 'avg_likes' : 'avg_views';

    const items = socData.publisher_metrics
      .filter(p => p.platform.toLowerCase() === platform.toLowerCase())
      .map(p => {
        const pIdx = PUBLISHERS.indexOf(p.publisher);
        return {
          publisher: p.publisher,
          pIdx: pIdx >= 0 ? pIdx : 0,
          val: p[valKey] || 0,
          postCount: p.post_count || 0,
          er: p.avg_engagement_rate || 0
        };
      })
      .filter(item => item.pIdx >= 0 && state.activePubs.has(item.pIdx) && item.val > 0);

    if (!items.length) {
      chartArea.innerHTML = `<div class="empty" style="padding:40px 0;text-align:center;color:#888;">No ${escapeHtml(platform)} ${escapeHtml(METRIC_LABELS[metricKey] || metricKey)} observations for selected publishers</div>`;
      snapshotArea.innerHTML = '<div class="muted" style="padding-top:16px">No active observations</div>';
      return;
    }

    items.sort((a, b) => b.val - a.val);

    // SVG Bar Chart Dimensions
    const w = Math.max(240, Math.round(chartArea.clientWidth || 440));
    const h = 240;
    const L = 50, R = 16, T = 16, B = 36;
    const maxVal = Math.max(...items.map(it => it.val), 10);
    const step = Math.pow(10, Math.floor(Math.log10(Math.max(maxVal / 4, 1))));
    const ceilVal = Math.ceil(maxVal / step) * step;

    const y = v => T + (h - T - B) * (1 - (v / ceilVal));

    let svg = `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="${escapeHtml(platform)} ${METRIC_LABELS[metricKey] || metricKey} across publishers">`;

    for (let j = 0; j <= 4; j++) {
      const v = (ceilVal * j) / 4;
      svg += `
        <line x1="${L}" x2="${w - R}" y1="${y(v)}" y2="${y(v)}" stroke="#e4e4e9" stroke-dasharray="2 2"/>
        <text class="axis" x="${L - 8}" y="${y(v) + 4}" text-anchor="end">${compactNum(Math.round(v))}</text>
      `;
    }

    const barWidth = Math.min(32, Math.max(12, Math.floor((w - L - R) / (items.length * 1.6))));
    const slotWidth = (w - L - R) / items.length;

    items.forEach((item, idx) => {
      const bx = L + idx * slotWidth + (slotWidth - barWidth) / 2;
      const by = y(item.val);
      const bh = Math.max(2, (h - B) - by);
      const color = PUB_COLORS[item.pIdx] || '#ff8c4e';
      const label = item.publisher.length > 8 ? item.publisher.slice(0, 7) + '…' : item.publisher;

      svg += `
        <rect x="${bx}" y="${by}" width="${barWidth}" height="${bh}" rx="4" fill="${color}" opacity="0.9">
          <title>${escapeHtml(item.publisher)}: ${item.val.toLocaleString()} ${METRIC_LABELS[metricKey] || metricKey} (${item.postCount} posts, ${item.er}% ER)</title>
        </rect>
        <text class="axis" x="${bx + barWidth / 2}" y="${h - 10}" text-anchor="middle" font-size="10">${escapeHtml(label)}</text>
      `;
    });

    svg += '</svg>';
    chartArea.innerHTML = svg;

    // Snapshot Widget Rankings
    const leader = items[0];
    snapshotArea.innerHTML = `
      <div class="snapshot-hero">
        <div class="snapshot-big">${compactNum(leader.val)}</div>
        <div class="snapshot-name">${escapeHtml(leader.publisher)} · ${leader.er ? leader.er.toFixed(1) + '% ER' : ''}</div>
      </div>
      <div class="snapshot-list">
        ${items.slice(1).map(it => {
          const isAO = it.publisher === 'AsiaOne';
          const pct = leader.val ? Math.round((it.val / leader.val) * 100) : 0;
          return `
            <div class="result ${isAO ? 'asiaone-result' : ''}">
              <div>
                <span>${escapeHtml(it.publisher)}</span>
                <strong>${compactNum(it.val)} <small style="font-weight:400;color:#888;">(${it.er ? it.er.toFixed(1) + '%' : ''})</small></strong>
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

  function renderSocialBreakdown(socData, platform) {
    const area = $('bpw-emoji-area');
    if (!area) return;

    area.hidden = false;
    area.style.display = '';

    const platName = platform.charAt(0).toUpperCase() + platform.slice(1);
    const titleEl = area.querySelector('h3');
    if (titleEl) titleEl.textContent = `${platName} 15-day lifecycle velocity`;
    const subEl = $('bpw-emoji-subtitle');
    if (subEl) subEl.textContent = 'raw_ingestion.social_metrics';

    const checkpoints = (socData && socData.lifecycle_checkpoints) || [];
    if (!socData || socData.status === 'SUSPENDED' || !checkpoints.length) {
      $('bpw-emojis').innerHTML = '<div class="muted" style="padding:24px;text-align:center;font-size:12px;">Stage 7 lifecycle velocity tracking suspended</div>';
      return;
    }

    const cpMap = {};
    checkpoints.forEach(c => {
      cpMap[c.checkpoint] = c;
    });

    const cpKeys = ['baseline', 'day3', 'day5', 'day8', 'day11', 'day15'];
    const cpLabels = ['Baseline', 'Day 3', 'Day 5', 'Day 8', 'Day 11', 'Day 15'];

    const rows = [
      {
        metric: 'Avg Views',
        vals: cpKeys.map(k => cpMap[k] ? compactNum(Math.round(cpMap[k].avg_views || 0)) : '--'),
        final: cpMap['day15'] && cpMap['baseline'] && cpMap['baseline'].avg_views > 0
               ? `+${Math.round(((cpMap['day15'].avg_views - cpMap['baseline'].avg_views) / cpMap['baseline'].avg_views) * 100)}%`
               : '--'
      },
      {
        metric: 'Avg Likes',
        vals: cpKeys.map(k => cpMap[k] ? compactNum(Math.round(cpMap[k].avg_likes || 0)) : '--'),
        final: cpMap['day15'] && cpMap['baseline'] && cpMap['baseline'].avg_likes > 0
               ? `+${Math.round(((cpMap['day15'].avg_likes - cpMap['baseline'].avg_likes) / cpMap['baseline'].avg_likes) * 100)}%`
               : '--'
      },
      {
        metric: 'Avg Comments',
        vals: cpKeys.map(k => cpMap[k] ? Math.round(cpMap[k].avg_comments || 0).toLocaleString() : '--'),
        final: cpMap['day15'] && cpMap['baseline'] && cpMap['baseline'].avg_comments > 0
               ? `+${Math.round(((cpMap['day15'].avg_comments - cpMap['baseline'].avg_comments) / cpMap['baseline'].avg_comments) * 100)}%`
               : '--'
      },
      {
        metric: 'Avg Engagement',
        vals: cpKeys.map(k => cpMap[k] && cpMap[k].avg_engagement_rate ? `${cpMap[k].avg_engagement_rate.toFixed(2)}%` : '--'),
        final: cpMap['day15'] && cpMap['day15'].avg_engagement_rate ? `${cpMap['day15'].avg_engagement_rate.toFixed(2)}%` : '--'
      },
      {
        metric: 'Observations',
        vals: cpKeys.map(k => cpMap[k] ? (cpMap[k].observation_count || 0).toString() : '0'),
        final: `${checkpoints.reduce((sum, c) => sum + (c.observation_count || 0), 0)} Total`
      }
    ];

    $('bpw-emojis').innerHTML = `
      <div class="emoji-row emoji-header">
        <span>Lifecycle Metric</span>
        ${cpLabels.map(l => `<span>${l}</span>`).join('')}
        <span>15d Growth</span>
      </div>
      ${rows.map((r, i) => `
        <div class="emoji-row ${i === 0 ? 'emoji-ao' : ''}">
          <span class="emoji-name">${escapeHtml(r.metric)}</span>
          ${r.vals.map((v, idx) => `<span class="emoji-count"><span class="emoji-mobile">${cpLabels[idx]}: </span>${v}</span>`).join('')}
          <strong class="emoji-total">${r.final}</strong>
        </div>
      `).join('')}
    `;
  }

  function renderStage7Placeholder(platName) {
    const chartArea = $('bpw-chart');
    const snapshotArea = $('bpw-results');

    chartArea.innerHTML = `
      <div class="stage7-placeholder" style="padding: 36px 20px; text-align: center;">
        <div style="display:inline-flex;align-items:center;justify-content:center;width:44px;height:44px;border-radius:22px;background:#f2f2f7;color:#8e8e93;margin-bottom:12px;">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="2" width="20" height="20" rx="5" ry="5"></rect><path d="M16 11.37A4 4 0 1 1 12.63 8 4 4 0 0 1 16 11.37z"></path><line x1="17.5" y1="6.5" x2="17.51" y2="6.5"></line></svg>
        </div>
        <div style="font-size:15px;font-weight:600;color:#1c1c1e;margin-bottom:6px;">${escapeHtml(platName)} Integration · Stage 7</div>
        <p style="font-size:13px;color:#8e8e93;max-width:380px;margin:0 auto 14px;line-height:1.45;">
          Social media ingestion for ${escapeHtml(platName)} is scheduled for Stage 7. Active ingestion currently monitors all 9 website publishers and 8 Telegram channels.
        </p>
        <span style="display:inline-block;padding:4px 12px;border-radius:12px;background:#e5e5ea;color:#3a3a3c;font-size:12px;font-weight:500;">
          Scope: Website &amp; Telegram (Stages 1–6)
        </span>
      </div>
    `;

    snapshotArea.innerHTML = `
      <div class="snapshot-hero" style="padding-top:20px;">
        <div class="snapshot-big" style="color:#8e8e93;font-size:28px;">Stage 7</div>
        <div class="snapshot-name">${escapeHtml(platName)} Scheduled</div>
      </div>
      <div style="font-size:12px;color:#8e8e93;padding:12px 0;line-height:1.45;">
        Native social media API collectors and checkpoint tracking will be activated during Stage 7.
      </div>
    `;
  }

  function renderWebsiteInfo() {
    const chartArea = $('bpw-chart');
    const snapshotArea = $('bpw-results');
    const ad = state.selectedAd;
    const pubList = ad ? ad.pubIndices.map(i => PUBLISHERS[i]) : PUBLISHERS;

    chartArea.innerHTML = `
      <div class="website-info-card" style="padding: 24px 16px;">
        <div style="display:flex;align-items:center;gap:8px;margin-bottom:10px;">
          <span style="display:inline-block;width:8px;height:8px;border-radius:4px;background:#34c759;"></span>
          <span style="font-size:14px;font-weight:600;color:#1c1c1e;">Daily Website Scrapers Active · 01:00 SGT</span>
        </div>
        <p style="font-size:13px;color:#636366;line-height:1.45;margin-bottom:16px;">
          All 9 canonical publishers are ingested daily via Apify tasks. Placements for <strong>${escapeHtml(ad ? ad.sponsor_name : 'all advertisers')}</strong> are identified using disclosure parsing, sponsor matching, and rule-based classifier passes.
        </p>
        <div style="display:grid;grid-template-columns:repeat(3, 1fr);gap:10px;">
          <div style="background:#f2f2f7;padding:12px;border-radius:10px;text-align:center;">
            <div style="font-size:18px;font-weight:700;color:#1c1c1e;">${ad ? (ad.unique_publishers || ad.pubIndices.length || 1) : (state.publishers ? state.publishers.length : 9)}</div>
            <div style="font-size:11px;color:#8e8e93;">Active Publishers</div>
          </div>
          <div style="background:#f2f2f7;padding:12px;border-radius:10px;text-align:center;">
            <div style="font-size:18px;font-weight:700;color:#1c1c1e;">${ad ? (ad.website_count != null ? ad.website_count : (ad.website_content != null ? ad.website_content : (ad.platform === 'Website' ? ad.total_content : ad.total_content))) : (state.summary && state.summary.website_content ? state.summary.website_content.exact : (state.summary && state.summary.platforms ? state.summary.platforms.website : 714))}</div>
            <div style="font-size:11px;color:#8e8e93;">Branded Articles</div>
          </div>
          <div style="background:#f2f2f7;padding:12px;border-radius:10px;text-align:center;">
            <div style="font-size:18px;font-weight:700;color:#1c1c1e;">100%</div>
            <div style="font-size:11px;color:#8e8e93;">Pipeline Delivery</div>
          </div>
        </div>
      </div>
    `;

    snapshotArea.innerHTML = `
      <div class="snapshot-hero">
        <div class="snapshot-big">${ad ? (ad.website_count != null ? ad.website_count : (ad.website_content != null ? ad.website_content : (ad.platform === 'Website' ? ad.total_content : ad.total_content))) : (state.summary && state.summary.website_content ? state.summary.website_content.exact : (state.summary && state.summary.platforms ? state.summary.platforms.website : 714))}</div>
        <div class="snapshot-name">${ad ? escapeHtml(ad.sponsor_name) : 'Website'} Placements</div>
      </div>
      <div class="snapshot-list" style="margin-top:12px;">
        ${pubList.slice(0, 4).map((pName) => `
          <div class="result">
            <div>
              <span>${escapeHtml(pName)}</span>
              <strong>Active</strong>
            </div>
            <div class="bar-track">
              <b style="width:100%;background:#ff8c4e"></b>
            </div>
          </div>
        `).join('')}
      </div>
    `;
  }

  function renderTelegramChartAndSnapshot(tgData) {
    const chartArea = $('bpw-chart');
    const snapshotArea = $('bpw-results');

    if (!tgData || !tgData.publisher_metrics || !tgData.publisher_metrics.length) {
      chartArea.innerHTML = '<div class="empty" style="padding:40px 0;text-align:center;color:#888;">No Telegram observations recorded</div>';
      snapshotArea.innerHTML = '<div class="muted" style="padding-top:16px">No Telegram data</div>';
      return;
    }

    const pubMetrics = tgData.publisher_metrics;
    const metricKey = state.metric;

    const valKey = metricKey === 'views' ? 'avg_views' : (metricKey === 'reactions' ? 'avg_reactions' : 'avg_forwards');
    const items = pubMetrics
      .map(p => {
        const pIdx = PUBLISHERS.indexOf(p.publisher);
        return {
          publisher: p.publisher,
          pIdx: pIdx >= 0 ? pIdx : 0,
          val: p[valKey] || 0,
          postCount: p.post_count || 0
        };
      })
      .filter(item => item.pIdx >= 0 && state.activePubs.has(item.pIdx) && item.val > 0);

    if (!items.length) {
      chartArea.innerHTML = '<div class="empty" style="padding:40px 0;text-align:center;color:#888;">No Telegram engagement data for selected publishers</div>';
      snapshotArea.innerHTML = '<div class="muted" style="padding-top:16px">No active observations</div>';
      return;
    }

    items.sort((a, b) => b.val - a.val);

    // SVG Bar Chart Dimensions
    const w = Math.max(240, Math.round(chartArea.clientWidth || 440));
    const h = 240;
    const L = 50, R = 16, T = 16, B = 36;
    const maxVal = Math.max(...items.map(it => it.val), 10);
    const step = Math.pow(10, Math.floor(Math.log10(Math.max(maxVal / 4, 1))));
    const ceilVal = Math.ceil(maxVal / step) * step;

    const y = v => T + (h - T - B) * (1 - (v / ceilVal));

    let svg = `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="Telegram ${METRIC_LABELS[metricKey]} across publishers">`;

    // Horizontal Grid Lines & Y-Axis Labels
    for (let j = 0; j <= 4; j++) {
      const v = (ceilVal * j) / 4;
      svg += `
        <line x1="${L}" x2="${w - R}" y1="${y(v)}" y2="${y(v)}" stroke="#e4e4e9" stroke-dasharray="2 2"/>
        <text class="axis" x="${L - 8}" y="${y(v) + 4}" text-anchor="end">${compactNum(Math.round(v))}</text>
      `;
    }

    // Bars for each publisher
    const barWidth = Math.min(32, Math.max(12, Math.floor((w - L - R) / (items.length * 1.6))));
    const slotWidth = (w - L - R) / items.length;

    items.forEach((item, idx) => {
      const bx = L + idx * slotWidth + (slotWidth - barWidth) / 2;
      const by = y(item.val);
      const bh = (h - B) - by;
      const color = PUB_COLORS[item.pIdx] || '#ff8c4e';
      const label = item.publisher.length > 8 ? item.publisher.slice(0, 7) + '…' : item.publisher;

      svg += `
        <rect x="${bx}" y="${by}" width="${barWidth}" height="${bh}" rx="4" fill="${color}" opacity="0.9">
          <title>${escapeHtml(item.publisher)}: ${item.val.toLocaleString()} ${METRIC_LABELS[metricKey] || metricKey} (${item.postCount} posts)</title>
        </rect>
        <text class="axis" x="${bx + barWidth / 2}" y="${h - 10}" text-anchor="middle" font-size="10">${escapeHtml(label)}</text>
      `;
    });

    svg += '</svg>';
    chartArea.innerHTML = svg;

    // Snapshot Widget Rankings
    const leader = items[0];
    snapshotArea.innerHTML = `
      <div class="snapshot-hero">
        <div class="snapshot-big">${compactNum(leader.val)}</div>
        <div class="snapshot-name">${escapeHtml(leader.publisher)}</div>
      </div>
      <div class="snapshot-list">
        ${items.slice(1).map(it => {
          const isAO = it.publisher === 'AsiaOne';
          const pct = leader.val ? Math.round((it.val / leader.val) * 100) : 0;
          return `
            <div class="result ${isAO ? 'asiaone-result' : ''}">
              <div>
                <span>${escapeHtml(it.publisher)}</span>
                <strong>${compactNum(it.val)}</strong>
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

  // 5. Telegram Reactions Table (Strict Telemetry from raw_ingestion.telegram_metrics)
  function renderTelegramReactions(tgData) {
    const area = $('bpw-emoji-area');
    if (!area) return;

    if (state.platform !== 'telegram' || !tgData) {
      area.hidden = true;
      area.style.display = 'none';
      return;
    }

    area.hidden = false;
    area.style.display = '';

    const titleEl = area.querySelector('h3');
    if (titleEl) titleEl.textContent = 'Telegram reactions';
    const subEl = $('bpw-emoji-subtitle');
    if (subEl) subEl.textContent = '48h · observations';

    const emojis = tgData.emoji_breakdown || [];
    if (!emojis.length) {
      $('bpw-emojis').innerHTML = '<div style="padding:16px;text-align:center;color:#888;">No emoji reactions recorded in raw_ingestion.telegram_metrics</div>';
      return;
    }

    const topEmojis = emojis.slice(0, 6);
    const totalReactions = emojis.reduce((sum, e) => sum + (e.count || 0), 0);

    $('bpw-emojis').innerHTML = `
      <div class="emoji-row emoji-header">
        <span>Channel</span>
        ${topEmojis.map(e => `<span>${e.emoji}</span>`).join('')}
        <span>Total</span>
      </div>
      ${(tgData.publisher_metrics || []).slice(0, 5).map((p) => {
        const isAO = p.publisher === 'AsiaOne';
        const chEmojis = (tgData.channel_emojis && tgData.channel_emojis[p.publisher]) || {};
        const pTotal = Object.values(chEmojis).reduce((a, b) => a + b, 0);
        return `
          <div class="emoji-row ${isAO ? 'emoji-ao' : ''}">
            <span class="emoji-name">${escapeHtml(p.publisher)}</span>
            ${topEmojis.map((e) => {
              const count = chEmojis[e.emoji];
              const displayCount = (count !== undefined && count > 0) ? count.toLocaleString() : '—';
              return `<span class="emoji-count"><span class="emoji-mobile">${e.emoji} </span>${displayCount}</span>`;
            }).join('')}
            <strong class="emoji-total"><span class="emoji-mobile">Total </span>${pTotal > 0 ? pTotal.toLocaleString() : '—'}</strong>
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
                  <td class="muted"><span class="pub-badge" style="font-size:10px;background:#f2f2f7;color:#555;">${escapeHtml(r.platform || 'Website')}</span> ${escapeHtml(r.format || 'Article')}</td>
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

        const range = computePresetDates(preset);
        state.startDate = range.start;
        state.endDate = range.end;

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
    if (sInput) sInput.value = state.startDate || '';
    if (eInput) eInput.value = state.endDate || '';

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

    const periodLabel = $('bpw-period-label');
    if (periodLabel) {
      periodLabel.textContent = formatPeriodLabel(state.startDate, state.endDate, state.datePreset);
    }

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
