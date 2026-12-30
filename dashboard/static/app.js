// BIM — Final Apple-Inspired Widget Dashboard Application
// Connects prototype widgets directly to live BigQuery serving tables and API endpoints
// Scoped advertiser performance & genuine autonomous telemetry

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

  const METRIC_LABELS = {
    views: 'Views',
    reactions: 'Reactions',
    forwards: 'Forwards',
    placements: 'Placements'
  };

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
    platform: 'all', // 'all' | 'website' | 'telegram'
    perfMetric: 'placements', // 'placements' | 'views' | 'reactions' | 'forwards'
    advertiserPerfData: null,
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
    if (p === '7d') suffix = 'Latest 7 Days · Singapore';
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
    } else if (preset === 'ytd') {
      const start = new Date(refDate.getFullYear(), 0, 1);
      return { start: toISO(start), end: toISO(refDate) };
    }
    return { start: '', end: '' };
  }

  // DOM Helper
  const $ = id => document.getElementById(id);

  function compactNum(v) {
    if (v == null || isNaN(v)) return '—';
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

  // ==========================================
  // SECTION A: MARKET OVERVIEW
  // ==========================================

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
      const isAllTime = state.datePreset === 'all' || !sumRes.sponsored_content || sumRes.sponsored_content.pct_change == null;
      const compLabel = (sumRes.sponsored_content && sumRes.sponsored_content.comparison_label) || 'all-time total';
      const uniqSponsors = sumRes.unique_sponsors ? (sumRes.unique_sponsors.exact || sumRes.unique_sponsors) : 0;
      const multiPub = sumRes.multi_publisher_sponsors ? (sumRes.multi_publisher_sponsors.exact || sumRes.multi_publisher_sponsors) : 0;
      const totalPkgs = sumRes.sponsored_packages ? (sumRes.sponsored_packages.exact || 0) : 0;

      $('hero-content-val').textContent = Number(currContent).toLocaleString();

      if (isAllTime) {
        $('hero-content-delta').innerHTML = `<span class="muted">${compLabel}</span>`;
      } else {
        const pctChange = sumRes.sponsored_content.pct_change >= 0 ? `+${sumRes.sponsored_content.pct_change}%` : `${sumRes.sponsored_content.pct_change}%`;
        $('hero-content-delta').innerHTML = `<strong>${pctChange}</strong> <span class="muted">${compLabel}</span>`;
      }

      $('kpi-adv-val').textContent = uniqSponsors;
      $('kpi-adv-sub').textContent = `Advertisers · ${multiPub} multi-publisher`;
      $('kpi-pkg-val').textContent = totalPkgs;

      // Render 4-Week Bar Chart with actual date labels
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
      const label = w.week_label || w.label || w.date_label || `W${idx + 1}`;
      return `
        <div class="week">
          <strong>${w.count || 0}</strong>
          <i style="height:${heightPx}px;${isLatest ? 'background:#FF5A1F;' : ''}"></i>
          <span>${escapeHtml(label)}</span>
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

  // ==========================================
  // SECTION B: ADVERTISER INTELLIGENCE
  // ==========================================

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
          ad.pubIndices = [1]; // Default Mothership
        }
        ad.isProspect = ad.is_prospect !== undefined ? ad.is_prospect : !pubList.includes('AsiaOne');
        ad.hasAsiaOne = ad.is_asiaone_client !== undefined ? ad.is_asiaone_client : pubList.includes('AsiaOne');
      });

      // Update Directory Count Label
      const countLabel = $('adv-dir-count-label');
      if (countLabel) {
        countLabel.textContent = `${state.advertisers.length} advertisers tracked`;
      }

      // Default selected advertiser: Grab or GXS Bank or first with multiple publishers
      const defaultAd = state.advertisers.find(a => a.sponsor_name === 'Grab') ||
                        state.advertisers.find(a => a.sponsor_name === 'GXS Bank') ||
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

    // Relationship Badge
    const badge = $('bpw-relationship-badge');
    if (badge) {
      if (ad.hasAsiaOne || ad.is_asiaone_client) {
        badge.textContent = 'AsiaOne Partner';
        badge.className = 'badge-relationship badge-partner';
      } else {
        badge.textContent = 'Competitor Prospect';
        badge.className = 'badge-relationship badge-prospect';
      }
    }

    // Populate Bento Summary Strip
    updateAdvertiserSummaryStrip(ad);

    // Load dynamic campaigns for this advertiser
    loadAdvertiserCampaigns(ad.sponsor_name);

    // Update recent content for selected advertiser
    updateRecentContentForAdvertiser(ad.sponsor_name);
  }

  function updateAdvertiserSummaryStrip(ad) {
    const placementsEl = $('adv-sum-placements');
    const campsEl = $('adv-sum-campaigns');
    const pubsEl = $('adv-sum-publishers');
    const aoShareEl = $('adv-sum-aoshare');

    const totalPlacements = ad.total_content || ad.placement_count || 0;
    const pubsCount = ad.unique_publishers || (ad.pubList ? ad.pubList.length : 1);
    const aoCount = ad.asiaone_count || 0;
    const aoShare = totalPlacements > 0 ? Math.round((aoCount / totalPlacements) * 100) : 0;

    if (placementsEl) placementsEl.textContent = totalPlacements.toLocaleString();
    if (pubsEl) pubsEl.textContent = pubsCount.toLocaleString();
    if (aoShareEl) aoShareEl.textContent = `${aoShare}%`;
    if (campsEl) campsEl.textContent = '…';
  }

  async function loadAdvertiserCampaigns(sponsorName) {
    const select = $('bpw-campaign');
    if (!select) return;
    select.innerHTML = '<option value="all">Loading flights...</option>';
    try {
      const res = await fetch(`/api/advertisers/${encodeURIComponent(sponsorName)}/campaigns`);
      const camps = await res.json();
      state.campaigns = Array.isArray(camps) ? camps : [];
      state.selectedCampaign = 'all';

      let totalPlacements = 0;
      state.campaigns.forEach(c => { totalPlacements += (c.placement_count || 1); });
      if (!totalPlacements && state.selectedAd) {
        totalPlacements = state.selectedAd.total_content || 0;
      }

      const campsEl = $('adv-sum-campaigns');
      if (campsEl) {
        campsEl.textContent = state.campaigns.length.toLocaleString();
      }

      let opts = `<option value="all" selected>All Placements (${totalPlacements})</option>`;
      state.campaigns.forEach((c) => {
        const typeBadge = c.campaign_type === 'package' ? '[Package] ' : (c.campaign_type === 'standalone' ? '[Standalone] ' : '');
        const title = c.clean_title || c.sample_title || 'Flight';
        const dateRange = (c.start_date && c.end_date) ? ` · ${c.start_date === c.end_date ? c.start_date : `${c.start_date} – ${c.end_date}`}` : '';
        const label = `${typeBadge}${title} (${c.placement_count} posts · ${c.publishers}${dateRange})`;
        opts += `<option value="${c.campaign_id}">${escapeHtml(label)}</option>`;
      });
      select.innerHTML = opts;
    } catch (e) {
      console.warn('Failed to load campaigns:', e);
      select.innerHTML = '<option value="all" selected>All Placements</option>';
      const campsEl = $('adv-sum-campaigns');
      if (campsEl) campsEl.textContent = '0';
    }

    updatePerformanceWidgets();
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
      container.innerHTML = '<div class="empty" style="padding:24px 0;text-align:center;color:#888;">No matching advertisers found</div>';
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

  // 4. Scoped Advertiser Performance & Telemetry (No Data Leak)
  async function fetchAdvertiserPerformance() {
    if (!state.selectedAd) return null;
    const sponsor = state.selectedAd.sponsor_name;
    const campaignId = state.selectedCampaign || 'all';
    const platform = state.platform || 'all';

    const p = new URLSearchParams();
    p.set('sponsor', sponsor);
    if (campaignId && campaignId !== 'all') {
      p.set('campaign_id', campaignId);
    }
    if (platform && platform !== 'all') {
      p.set('platform', platform);
    }
    if (state.startDate) p.set('start_date', state.startDate);
    if (state.endDate) p.set('end_date', state.endDate);

    try {
      const res = await fetch(`/api/dashboard/advertiser-performance?${p.toString()}`);
      const data = await res.json();
      state.advertiserPerfData = data;
      return data;
    } catch (e) {
      console.warn('Failed to fetch advertiser performance:', e);
      return null;
    }
  }

  async function updatePerformanceWidgets() {
    if (!state.selectedAd) return;

    const perfData = await fetchAdvertiserPerformance();
    if (!perfData) return;

    const isCampaign = state.selectedCampaign && state.selectedCampaign !== 'all';
    const pubsSummary = perfData.publishers_summary || [];

    // Sync activePubs if needed
    const presentPubIndices = pubsSummary.map(p => PUBLISHERS.indexOf(p.publisher)).filter(i => i >= 0);
    if (presentPubIndices.length > 0 && isCampaign) {
      state.activePubs = new Set(presentPubIndices);
    }

    // 1. Publisher Pill Toggles
    const pubToggleContainer = $('bpw-publishers');
    if (pubToggleContainer) {
      if (presentPubIndices.length > 0) {
        pubToggleContainer.style.display = 'flex';
        pubToggleContainer.innerHTML = presentPubIndices.map(i => `
          <button class="cursor-interaction" data-pub-idx="${i}" aria-pressed="${state.activePubs.has(i)}">
            <i class="swatch" style="border-color:${PUB_COLORS[i]};border-top-style:${i === 0 ? 'solid' : 'dashed'}"></i>
            ${PUBLISHERS[i]}
          </button>
        `).join('');
      } else {
        pubToggleContainer.style.display = 'none';
      }
    }

    // 2. Metric Segment Buttons
    const metricsContainer = $('bpw-metrics');
    if (metricsContainer) {
      if (!isCampaign) {
        metricsContainer.style.display = 'flex';
        const availableMetrics = ['placements', 'views', 'reactions', 'forwards'];
        metricsContainer.innerHTML = availableMetrics.map(m => `
          <button class="cursor-interaction" data-perf-metric="${m}" aria-pressed="${state.perfMetric === m}">
            ${METRIC_LABELS[m] || m}
          </button>
        `).join('');
      } else {
        metricsContainer.style.display = 'none';
      }
    }

    // 3. Main Chart / Content View
    if (perfData.is_suspended) {
      $('bpw-perf-title').textContent = `${perfData.sponsor || 'Advertiser'} · Stage 7 Preview`;
      $('bpw-chart-subtitle').textContent = perfData.suspended_message || 'Social media tracking suspended';
      const chartArea = $('bpw-chart');
      if (chartArea) {
        chartArea.innerHTML = `
          <div class="empty" style="padding:48px 24px;text-align:center;">
            <div style="font-size:28px;margin-bottom:8px;">⏸️</div>
            <div style="font-size:15px;font-weight:600;color:#1d1d1f;margin-bottom:6px;">Stage 7 Social Media Ingestion Suspended</div>
            <div style="font-size:13px;color:#86868b;max-width:420px;margin:0 auto;line-height:1.4;">${escapeHtml(perfData.suspended_message || 'Instagram, Facebook, and TikTok tracking are suspended to prevent third-party API costs.')}</div>
          </div>
        `;
      }
      const snap = $('bpw-results');
      if (snap) {
        snap.innerHTML = `
          <div class="pos-card" style="text-align:center;padding:32px 16px;">
            <div style="font-size:13px;color:#86868b;">Platform tracking inactive</div>
            <div style="font-size:12px;color:#a1a1a6;margin-top:8px;">Zero API usage incurred</div>
          </div>
        `;
      }
      renderCompactReactions([], perfData);
      return;
    }

    if (!isCampaign) {
      // Publisher Comparison View
      $('bpw-perf-title').textContent = `Publisher comparison · ${perfData.sponsor}`;
      $('bpw-chart-subtitle').textContent = `${perfData.total_placements} placements across ${pubsSummary.length} publishers`;
      renderPublisherComparison(perfData);
      renderAsiaOnePositioning(perfData.asiaone_positioning);
    } else {
      // Individual Campaign View
      const cd = perfData.campaign_details || {};
      const typeLabel = cd.campaign_type ? cd.campaign_type.toUpperCase() : 'CAMPAIGN';
      $('bpw-perf-title').textContent = `${typeLabel}: ${cd.sample_title || 'Campaign'}`;
      $('bpw-chart-subtitle').textContent = `${cd.placement_count || 0} placements · ${cd.start_date || 'Flight'}`;
      renderCampaignFlight(perfData);
      renderCampaignPlacementSnapshot(perfData);
    }

    // 4. Reactions Breakdown
    renderCompactReactions(perfData.emoji_breakdown, perfData);
  }

  function renderPublisherComparison(perfData) {
    const chartArea = $('bpw-chart');
    if (!chartArea) return;

    const pubs = (perfData.publishers_summary || []).filter(p => {
      const idx = PUBLISHERS.indexOf(p.publisher);
      return idx >= 0 && state.activePubs.has(idx);
    });

    if (!pubs.length) {
      chartArea.innerHTML = '<div class="empty" style="padding:40px 0;text-align:center;color:#888;">No placements observed for selected publishers</div>';
      return;
    }

    const metric = state.perfMetric || 'placements';
    const getVal = p => {
      if (metric === 'views') return p.avg_views || 0;
      if (metric === 'reactions') return p.avg_reactions || 0;
      if (metric === 'forwards') return p.avg_forwards || 0;
      return p.placement_count || 0;
    };

    const maxVal = Math.max(...pubs.map(getVal), 1);

    // Render Clean Apple-Style Comparison Rows
    chartArea.innerHTML = `
      <div class="pub-comp-card">
        ${pubs.map(p => {
          const idx = PUBLISHERS.indexOf(p.publisher);
          const color = PUB_COLORS[idx] || '#FF5A1F';
          const val = getVal(p);
          const pct = Math.round((val / maxVal) * 100);
          const tgCount = p.telegram_placements ?? p.telegram_count ?? 0;
          const webCount = p.website_placements ?? p.website_count ?? 0;
          const hasTg = tgCount > 0;
          const sampleSize = p.sample_size ?? tgCount;
          const isAO = p.publisher === 'AsiaOne';

          let metricDetail = '';
          if (metric === 'placements') {
            const parts = [];
            if (webCount > 0) parts.push(`${webCount} web`);
            if (tgCount > 0) parts.push(`${tgCount} tg`);
            metricDetail = parts.join(' · ') || `${val} total`;
          } else if (metric === 'views') {
            metricDetail = hasTg ? `avg ${compactNum(p.avg_views)} (${sampleSize} tg)` : 'No TG posts';
          } else if (metric === 'reactions') {
            metricDetail = hasTg ? `avg ${p.avg_reactions} reactions` : 'No TG posts';
          } else if (metric === 'forwards') {
            metricDetail = hasTg ? `avg ${p.avg_forwards} forwards` : 'No TG posts';
          }

          return `
            <div class="pub-comp-row ${isAO ? 'pub-comp-ao' : ''}">
              <div class="pub-comp-info">
                <i class="swatch" style="border-color:${color};border-top-style:${idx === 0 ? 'solid' : 'dashed'}"></i>
                <span>${escapeHtml(p.publisher)}</span>
              </div>
              <div class="pub-comp-bar-wrapper">
                <div class="pub-comp-bar" style="width:${pct}%;background:${color};"></div>
              </div>
              <div class="pub-comp-metrics">
                <strong>${val.toLocaleString()}</strong>
                <span class="muted" style="font-size:11px;">${metricDetail}</span>
              </div>
            </div>
          `;
        }).join('')}
      </div>
    `;
  }

  function renderAsiaOnePositioning(pos) {
    const snap = $('bpw-results');
    if (!snap || !pos) return;

    $('bpw-snapshot-title').textContent = 'AsiaOne positioning';
    $('bpw-summary-label').textContent = pos.is_client ? 'Active Client Overview' : 'Sales Prospect Opportunity';

    snap.innerHTML = `
      <div class="pos-card">
        <div class="pos-hero">
          <div class="pos-hero-val">${pos.asiaone_share_pct}%</div>
          <div class="pos-hero-lbl">AsiaOne Share · ${pos.asiaone_placements} of ${pos.total_placements} posts</div>
        </div>
        <div class="pos-insight">
          ${escapeHtml(pos.sales_insight)}
        </div>
        ${pos.top_competitors && pos.top_competitors.length ? `
          <div class="pos-competitors">
            <div style="font-size:11.5px;font-weight:600;color:#dedee4;margin-bottom:2px;">Competitor Placements</div>
            ${pos.top_competitors.slice(0, 4).map(c => `
              <div class="pos-comp-item">
                <span>${escapeHtml(c.publisher)}</span>
                <strong>${c.placement_count} posts (${c.share_pct}%)</strong>
              </div>
              <div class="pos-comp-bar">
                <div class="pos-comp-fill" style="width:${c.share_pct}%;"></div>
              </div>
            `).join('')}
          </div>
        ` : ''}
      </div>
    `;
  }

  function renderCampaignFlight(perfData) {
    const chartArea = $('bpw-chart');
    if (!chartArea) return;

    const cd = perfData.campaign_details;
    if (!cd) {
      chartArea.innerHTML = '<div class="empty" style="padding:24px;text-align:center;color:#888;">Flight details unavailable</div>';
      return;
    }

    if (cd.has_checkpoints && cd.checkpoint_curves && cd.checkpoint_curves.length > 0) {
      // 5-Checkpoint Velocity View
      chartArea.innerHTML = `
        <div class="campaign-flight-card">
          <div class="flight-meta">
            <span><strong>Verified Checkpoint Curves</strong></span>
            <span>raw_ingestion.telegram_metrics</span>
          </div>
          ${cd.checkpoint_curves.map(curve => `
            <div style="margin-top:8px;">
              <div style="font-size:12.5px;font-weight:600;margin-bottom:6px;">
                <a href="${curve.content_url || '#'}" target="_blank" rel="noopener noreferrer" style="color:#1d1d1f;text-decoration:none;">${escapeHtml(curve.post_title)} ↗</a>
                <span class="pub-badge" style="margin-left:6px;">${escapeHtml(curve.publisher)}</span>
              </div>
              <div class="flight-checkpoints">
                ${curve.points.map(pt => {
                  const hasViews = pt.views != null;
                  return `
                    <div class="cp-node">
                      <div class="cp-time">${pt.checkpoint}</div>
                      <div class="cp-views" style="${hasViews ? 'color:#1d1d1f;' : 'color:#a1a1a6;'}">${hasViews ? compactNum(pt.views) : 'Pending'}</div>
                      <div style="font-size:10px;color:#8e8e93;margin-top:2px;">${pt.reactions != null ? pt.reactions + ' rx' : '—'}</div>
                    </div>
                  `;
                }).join('')}
              </div>
            </div>
          `).join('')}
        </div>
      `;
      return;
    }

    if (cd.has_baseline && cd.baseline_snapshots && cd.baseline_snapshots.length > 0) {
      // Baseline Snapshot View
      chartArea.innerHTML = `
        <div class="campaign-flight-card">
          <div class="flight-meta">
            <span><strong>Baseline Telemetry Snapshot</strong></span>
            <span>raw_ingestion.telegram_metrics</span>
          </div>
          ${cd.baseline_snapshots.map(b => `
            <div style="margin-top:8px;background:#fff;border:1px solid #e1e1e6;border-radius:8px;padding:12px;">
              <div style="font-size:13px;font-weight:600;">
                <a href="${b.content_url || '#'}" target="_blank" rel="noopener noreferrer" style="color:#1d1d1f;text-decoration:none;">${escapeHtml(b.post_title)} ↗</a>
                <span class="pub-badge" style="margin-left:6px;">${escapeHtml(b.publisher)}</span>
              </div>
              <div style="display:flex;gap:16px;margin-top:8px;font-size:12.5px;">
                <div><strong>${compactNum(b.views)}</strong> <span class="muted">Views</span></div>
                <div><strong>${b.reactions != null ? b.reactions.toLocaleString() : '—'}</strong> <span class="muted">Reactions</span></div>
                <div><strong>${b.forwards != null ? b.forwards.toLocaleString() : '—'}</strong> <span class="muted">Forwards</span></div>
              </div>
            </div>
          `).join('')}
        </div>
      `;
      return;
    }

    // Website-only or content list
    const placements = cd.placements || [];
    chartArea.innerHTML = `
      <div class="campaign-flight-card">
        <div class="flight-meta">
          <span><strong>Sponsored Content Items (${placements.length})</strong></span>
          <span>Website &amp; Telegram Ingestion</span>
        </div>
        <div style="display:flex;flex-direction:column;gap:8px;margin-top:8px;">
          ${placements.map(p => `
            <div style="background:#fff;border:1px solid #e1e1e6;border-radius:8px;padding:10px 12px;display:flex;align-items:center;justify-content:space-between;gap:12px;">
              <div>
                <a href="${p.content_url || '#'}" target="_blank" rel="noopener noreferrer" style="font-size:12.5px;font-weight:600;color:#1d1d1f;text-decoration:none;">${escapeHtml(p.title)} ↗</a>
                <div class="muted" style="font-size:11px;margin-top:2px;">${escapeHtml(p.publisher)} · ${escapeHtml(p.platform)} · ${formatDate(p.published_date)}</div>
              </div>
              <span class="pub-badge ${p.publisher === 'AsiaOne' ? 'ao' : ''}">${escapeHtml(p.publisher)}</span>
            </div>
          `).join('')}
        </div>
      </div>
    `;
  }

  function renderCampaignPlacementSnapshot(perfData) {
    const snap = $('bpw-results');
    if (!snap) return;

    const cd = perfData.campaign_details || {};
    $('bpw-snapshot-title').textContent = 'Flight overview';
    $('bpw-summary-label').textContent = `${cd.campaign_type || 'Campaign'} Scope`;

    snap.innerHTML = `
      <div class="pos-card">
        <div class="pos-hero">
          <div class="pos-hero-val">${cd.placement_count || 0}</div>
          <div class="pos-hero-lbl">Total Placements in Flight</div>
        </div>
        <div class="pos-insight">
          Flight Active: <strong>${formatDate(cd.start_date)}</strong> ${cd.end_date !== cd.start_date ? `to <strong>${formatDate(cd.end_date)}</strong>` : ''}
        </div>
        <div class="pos-competitors">
          <div style="font-size:11.5px;font-weight:600;color:#dedee4;margin-bottom:4px;">Publishers in Flight</div>
          ${(perfData.publishers_summary || []).map(p => `
            <div class="pos-comp-item">
              <span>${escapeHtml(p.publisher)}</span>
              <strong>${p.placement_count} posts</strong>
            </div>
          `).join('')}
        </div>
      </div>
    `;
  }

  function renderCompactReactions(emojis, perfData) {
    const area = $('bpw-emoji-area');
    const container = $('bpw-emojis');
    const sub = $('bpw-emoji-subtitle');
    if (!area || !container) return;

    const totalFromPerf = perfData && typeof perfData.total_reactions === 'number' ? perfData.total_reactions : null;

    if (!emojis || !emojis.length) {
      if (totalFromPerf && totalFromPerf > 0) {
        if (sub) sub.textContent = `${totalFromPerf.toLocaleString()} total reactions recorded`;
        container.innerHTML = `<div class="muted" style="padding:12px;text-align:center;font-size:12px;">Individual emoji breakdown unavailable for historical baseline posts (${totalFromPerf.toLocaleString()} total reactions observed across tracked posts)</div>`;
      } else {
        container.innerHTML = '<div class="muted" style="padding:12px;text-align:center;font-size:12px;">No Telegram emoji reactions observed for selected scope</div>';
        if (sub) sub.textContent = '0 reactions observed';
      }
      return;
    }

    const total = emojis.reduce((s, e) => s + (e.count || 0), 0);
    const displayTotal = total > 0 ? total : (totalFromPerf || 0);
    if (sub) sub.textContent = `${displayTotal.toLocaleString()} total reactions observed`;

    container.innerHTML = `
      <div class="emoji-pill-grid">
        ${emojis.slice(0, 10).map(e => `
          <div class="emoji-pill">
            <span class="emoji-sym">${e.emoji}</span>
            <span class="emoji-val">${e.count.toLocaleString()}</span>
          </div>
        `).join('')}
      </div>
    `;
  }

  // ==========================================
  // SECTION C: CROSS-MARKET ANALYSIS
  // ==========================================

  function normalizeCrossMarket(data) {
    if (!data) return { industry_publisher: [], publisher_format: [] };
    let indRows = data.industry_publisher || [];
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
                    <td class="${idx === 0 ? 'ao' : ''} cell-interactive" style="${heatStyle(val, maxVal)}" data-industry="${escapeHtml(r.industry)}" data-publisher="${escapeHtml(c)}" data-count="${val}">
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
            ${rows.map((r) => {
              const isAO = r.publisher === 'AsiaOne';
              return `
                <tr>
                  <td class="${isAO ? 'aotext' : ''}">${escapeHtml(r.publisher || 'Unknown')}</td>
                  ${cols.map(c => {
                    const val = r[c] || 0;
                    return `
                      <td class="${isAO ? 'ao' : ''} cell-interactive" style="${heatStyle(val, maxVal)}" data-publisher="${escapeHtml(r.publisher)}" data-format="${escapeHtml(c)}" data-count="${val}">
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
      const indAttr = isInd ? `data-industry="${escapeHtml(row.industry)}"` : '';
      const pubAttr = isInd ? `data-publisher="${escapeHtml(c)}"` : `data-publisher="${escapeHtml(row.publisher)}"`;
      const fmtAttr = !isInd ? `data-format="${escapeHtml(c)}"` : '';

      return `
        <div class="tile ${isAO ? 'ao' : ''} cell-interactive" style="${heatStyle(val, maxVal)}" ${indAttr} ${pubAttr} ${fmtAttr}>
          <span>${c}</span>
          <strong>${val || '–'}</strong>
        </div>
      `;
    }).join('');
  }

  // ==========================================
  // BOTTOM OVERVIEW: PUBLISHER SHARE & BADGES
  // ==========================================

  async function loadPublisherShare() {
    try {
      const q = dateParams();
      const qStr = q ? `?${q}` : '';
      const data = await fetch(`/api/dashboard/publishers${qStr}`).then(r => r.json());
      const ranking = data.publishers_share || data.top_publishers || data.publishers || [];
      state.publishers = ranking;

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
        const sharePct = (p.percentage != null) ? `${p.percentage}%` : `${pct}%`;

        return `
          <div class="rank ${isAO ? 'ao' : ''}">
            <span>${escapeHtml(name)}</span>
            <div class="track">
              <b style="width:${pct}%"></b>
            </div>
            <strong style="text-align:right">${count.toLocaleString()} <span style="font-size:11px;font-weight:400;color:#86868b;">(${sharePct})</span></strong>
          </div>
        `;
      }).join('');
    } catch (e) {
      console.error('Error loading publisher share:', e);
    }
  }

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

  // ==========================================
  // MODALS & CONTENT EXPLORER
  // ==========================================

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

  // ==========================================
  // EVENT LISTENERS & DELEGATION
  // ==========================================

  function initEvents() {
    // Advertiser Directory Filters (All / Prospects / AsiaOne clients)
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

    // Advertiser Row Click
    $('bpw-ads').addEventListener('click', e => {
      const btn = e.target.closest('button[data-ad-idx]');
      if (!btn) return;
      const idx = parseInt(btn.dataset.adIdx, 10);
      if (state.advertisers[idx]) {
        selectAdvertiser(state.advertisers[idx]);
        renderAdvertiserTable();
      }
    });

    // Show More / Fewer Advertisers
    $('bpw-more').addEventListener('click', () => {
      state.expandedAds = !state.expandedAds;
      renderAdvertiserTable();
    });

    // Campaign Selector Change
    const campSelect = $('bpw-campaign');
    if (campSelect) {
      campSelect.addEventListener('change', e => {
        state.selectedCampaign = e.target.value;
        updatePerformanceWidgets();
      });
    }

    // Platform Selector Change
    const platSelect = $('bpw-platform');
    if (platSelect) {
      platSelect.addEventListener('change', e => {
        state.platform = e.target.value;
        updatePerformanceWidgets();
      });
    }

    // Performance Metric Toggle (Placements / Views / Reactions / Forwards)
    $('bpw-metrics').addEventListener('click', e => {
      const btn = e.target.closest('button[data-perf-metric]');
      if (!btn) return;
      state.perfMetric = btn.dataset.perfMetric;
      $('bpw-metrics').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b === btn));
      if (state.advertiserPerfData) {
        renderPublisherComparison(state.advertiserPerfData);
      }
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
      $('bpw-publishers').querySelectorAll('button').forEach(b => {
        const pIdx = parseInt(b.dataset.pubIdx, 10);
        b.setAttribute('aria-pressed', state.activePubs.has(pIdx));
      });
      if (state.advertiserPerfData && (!state.selectedCampaign || state.selectedCampaign === 'all')) {
        renderPublisherComparison(state.advertiserPerfData);
      }
    });

    // Cross-Market View Switch (Industry vs Format)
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

    // Cross-Market Heatmap Cell Click -> Opens Content Explorer Pre-Filtered
    const handleHeatCellClick = e => {
      const cell = e.target.closest('.cell-interactive');
      if (!cell) return;
      const pub = cell.dataset.publisher || 'All';
      const ind = cell.dataset.industry || '';
      const fmt = cell.dataset.format || 'All';

      showModal('modal-content-explorer');
      if ($('explorer-search')) $('explorer-search').value = ind;
      if ($('explorer-pub-filter')) $('explorer-pub-filter').value = pub;
      if ($('explorer-fmt-filter')) $('explorer-fmt-filter').value = fmt;
      loadContentExplorer(1);
    };

    $('bpw-matrix').addEventListener('click', handleHeatCellClick);
    $('bpw-tiles').addEventListener('click', handleHeatCellClick);

    // Sales Opportunity: "View prospects ↗" activates Directory Prospects tab & scrolls
    const btnProspects = $('btn-view-prospects');
    if (btnProspects) {
      btnProspects.addEventListener('click', () => {
        state.filter = 'prospects';
        state.expandedAds = false;
        state.searchQuery = '';
        if ($('bpw-search')) $('bpw-search').value = '';
        $('bpw-filters').querySelectorAll('button').forEach(b => {
          b.setAttribute('aria-pressed', b.dataset.filter === 'prospects');
        });
        renderAdvertiserTable();
        const section = $('bpw-advertiser-section');
        if (section) {
          section.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      });
    }

    // Content Explorer Modal
    $('btn-open-explorer').addEventListener('click', () => {
      showModal('modal-content-explorer');
      loadContentExplorer(1);
    });

    $('btn-close-explorer').addEventListener('click', () => {
      hideModal('modal-content-explorer');
    });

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
    });

    // Close modals on Escape key
    window.addEventListener('keydown', e => {
      if (e.key === 'Escape') {
        hideModal('modal-content-explorer');
      }
    });

    // Date Range Presets (all, 7d, 30d, ytd, custom)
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
  }

  // Master Dashboard Data Reload on Date Change
  async function reloadAllDashboardData() {
    const periodLabel = $('bpw-period-label');
    if (periodLabel) {
      periodLabel.textContent = formatPeriodLabel(state.startDate, state.endDate, state.datePreset);
    }

    const sInput = $('bpw-start-date');
    const eInput = $('bpw-end-date');
    if (sInput) sInput.value = state.startDate || '';
    if (eInput) eInput.value = state.endDate || '';

    const presetContainer = $('bpw-date-presets');
    if (presetContainer) {
      presetContainer.querySelectorAll('button').forEach(b => {
        b.setAttribute('aria-pressed', b.dataset.preset === state.datePreset);
      });
    }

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