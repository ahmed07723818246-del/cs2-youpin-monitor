// ==UserScript==
// @name         悠悠有品 CS2 高价贴纸枪雷达 (SP%秒算 + 一键只看高价贴纸)
// @namespace    https://xgod.dpdns.org/
// @version      1.0.1
// @description  在悠悠有品商品列表页直接标注每把在售枪皮的贴纸实时市价、贴纸总值、溢价金额与吃贴率(SP%)；支持一键隐藏无高价印花的普通枪皮、按SP%/溢价/低价重排当前页。纯本地页面增强，不额外请求悠悠接口。
// @author       xgod.dpdns.org
// @match        https://www.youpin898.com/*
// @match        https://youpin898.com/*
// @match        https://xgod.dpdns.org/*
// @connect      xgod.dpdns.org
// @grant        GM_xmlhttpRequest
// @grant        GM_addStyle
// @grant        GM_getValue
// @grant        GM_setValue
// @downloadURL  https://xgod.dpdns.org/userscript/youpin-sticker-radar.user.js
// @updateURL    https://xgod.dpdns.org/userscript/youpin-sticker-radar.user.js
// @run-at       document-idle
// ==/UserScript==

(function () {
  'use strict';

  const SCRIPT_VERSION = '1.0.1';
  if (window.location.hostname === 'xgod.dpdns.org') {
    document.documentElement.dataset.ypsrVersion = SCRIPT_VERSION;
    window.dispatchEvent(new CustomEvent('ypsr-ready', { detail: { version: SCRIPT_VERSION } }));
    return;
  }

  const PRICE_API_URL = 'https://xgod.dpdns.org/data/sticker_prices.json';
  const STORAGE_KEY = 'ypsr_prefs_v1';
  const BASE_PRICE_CACHE_KEY = 'ypsr_base_prices_v1';

  const DEFAULT_PREFS = {
    onlyHigh: false,      // 一键只看高价贴纸枪
    minPrice: 100,        // 门槛金额（元）
    thresholdMode: 'any', // 'any': 单张贴纸 >= 门槛 | 'sum': 贴纸总价 >= 门槛
    sortMode: 'default',  // 'default' | 'spAsc' | 'overpayAsc' | 'priceAsc' | 'stickerDesc'
    collapsed: false,
  };

  function loadJson(key, fallback) {
    try {
      const raw = typeof GM_getValue === 'function' ? GM_getValue(key, '') : localStorage.getItem(key);
      if (!raw) return { ...fallback };
      return { ...fallback, ...JSON.parse(raw) };
    } catch (e) {
      return { ...fallback };
    }
  }

  function saveJson(key, val) {
    try {
      const txt = JSON.stringify(val);
      if (typeof GM_setValue === 'function') GM_setValue(key, txt);
      else localStorage.setItem(key, txt);
    } catch (e) {}
  }

  const prefs = loadJson(STORAGE_KEY, DEFAULT_PREFS);
  const basePriceCache = loadJson(BASE_PRICE_CACHE_KEY, {});

  let stickerDict = {};        // normalized_name -> RMB price
  let stickerUpdatedAt = '';
  let stickerCount = 0;
  let stickerGe100 = 0;
  let hotGunsMap = {};         // gun -> [{n, p, y}]
  let dictLoaded = false;

  let manualBaseByTpl = {};    // templateId -> manual override base price
  let lastUrl = '';
  let isApplying = false;
  let applyTimer = null;

  // ==================== 样式注入 ====================
  const CSS = `
    #ypsr-bar {
      position: fixed;
      right: 18px;
      bottom: 18px;
      z-index: 99999;
      width: 390px;
      max-width: calc(100vw - 24px);
      background: rgba(15, 23, 42, 0.94);
      color: #f1f5f9;
      border: 1px solid rgba(56, 189, 248, 0.35);
      border-radius: 12px;
      box-shadow: 0 12px 32px rgba(0, 0, 0, 0.42);
      backdrop-filter: blur(10px);
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif;
      font-size: 12px;
      line-height: 1.45;
    }
    #ypsr-bar.collapsed {
      width: auto;
    }
    .ypsr-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding: 9px 12px;
      border-bottom: 1px solid rgba(148, 163, 184, 0.18);
      cursor: pointer;
      user-select: none;
    }
    #ypsr-bar.collapsed .ypsr-head {
      border-bottom: none;
    }
    .ypsr-title {
      font-weight: 700;
      font-size: 13px;
      display: flex;
      align-items: center;
      gap: 6px;
      color: #38bdf8;
    }
    .ypsr-body {
      padding: 10px 12px 12px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    #ypsr-bar.collapsed .ypsr-body {
      display: none;
    }
    .ypsr-row {
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }
    .ypsr-btn {
      border: 1px solid rgba(148, 163, 184, 0.35);
      background: rgba(30, 41, 59, 0.9);
      color: #e2e8f0;
      border-radius: 6px;
      padding: 4px 9px;
      font-size: 12px;
      cursor: pointer;
      transition: all .15s;
    }
    .ypsr-btn:hover {
      border-color: #38bdf8;
      color: #ffffff;
    }
    .ypsr-btn.active {
      background: linear-gradient(135deg, #10b981, #059669);
      border-color: #34d399;
      color: #ffffff;
      font-weight: 700;
    }
    .ypsr-select, .ypsr-input {
      background: rgba(15, 23, 42, 0.95);
      color: #f8fafc;
      border: 1px solid rgba(148, 163, 184, 0.35);
      border-radius: 6px;
      padding: 3px 7px;
      font-size: 12px;
      outline: none;
    }
    .ypsr-input {
      width: 82px;
    }
    .ypsr-select:focus, .ypsr-input:focus {
      border-color: #38bdf8;
    }
    .ypsr-stat {
      background: rgba(30, 41, 59, 0.72);
      border: 1px solid rgba(148, 163, 184, 0.18);
      border-radius: 8px;
      padding: 7px 9px;
      font-size: 12px;
      color: #cbd5e1;
    }
    .ypsr-stat strong {
      color: #34d399;
    }
    .ypsr-tip {
      font-size: 11px;
      color: #fbbf24;
      background: rgba(245, 158, 11, 0.12);
      border: 1px solid rgba(245, 158, 11, 0.28);
      border-radius: 6px;
      padding: 5px 8px;
    }
    .ypsr-muted {
      color: #94a3b8;
      font-size: 11px;
    }
    /* 行内贴纸价格标注 */
    .ypsr-sticker-tags {
      display: flex;
      flex-wrap: wrap;
      gap: 4px;
      margin-top: 5px;
      max-width: 320px;
    }
    .ypsr-stag {
      display: inline-flex;
      align-items: center;
      gap: 3px;
      padding: 1px 6px;
      border-radius: 4px;
      font-size: 11px;
      line-height: 1.4;
      background: rgba(100, 116, 139, 0.14);
      color: #475569;
      border: 1px solid rgba(100, 116, 139, 0.25);
      white-space: nowrap;
      max-width: 240px;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .ypsr-stag.high {
      background: rgba(245, 158, 11, 0.16);
      color: #b45309;
      border-color: rgba(245, 158, 11, 0.55);
      font-weight: 700;
    }
    .ypsr-stag.ultra {
      background: rgba(239, 68, 68, 0.14);
      color: #b91c1c;
      border-color: rgba(239, 68, 68, 0.55);
      font-weight: 700;
    }
    .ypsr-stag.scraped {
      opacity: 0.72;
      text-decoration: line-through;
    }
    /* 行内 SP% 溢价标注 */
    .ypsr-price-meta {
      margin-top: 4px;
      display: flex;
      flex-direction: column;
      gap: 2px;
      font-size: 11px;
      line-height: 1.35;
    }
    .ypsr-sp-pill {
      display: inline-block;
      width: fit-content;
      padding: 1px 6px;
      border-radius: 4px;
      font-weight: 700;
      font-size: 11px;
    }
    .ypsr-sp-free { background: #dcfce7; color: #15803d; border: 1px solid #4ade80; }
    .ypsr-sp-steal { background: #d1fae5; color: #047857; border: 1px solid #34d399; }
    .ypsr-sp-good { background: #e0f2fe; color: #0369a1; border: 1px solid #38bdf8; }
    .ypsr-sp-mid { background: #fef3c7; color: #b45309; border: 1px solid #fbbf24; }
    .ypsr-sp-high { background: #fee2e2; color: #b91c1c; border: 1px solid #f87171; }

    tr.ypsr-row-hit > td:first-child {
      box-shadow: inset 4px 0 0 #10b981 !important;
    }
    tr.ypsr-row-hidden {
      display: none !important;
    }
    .ypsr-guns-drawer {
      max-height: 150px;
      overflow-y: auto;
      border-top: 1px solid rgba(148, 163, 184, 0.16);
      padding-top: 6px;
      display: flex;
      flex-direction: column;
      gap: 5px;
    }
    .ypsr-gun-links {
      display: flex;
      flex-wrap: wrap;
      gap: 4px;
    }
    .ypsr-gun-link {
      color: #93c5fd;
      text-decoration: none;
      background: rgba(59, 130, 246, 0.14);
      border: 1px solid rgba(59, 130, 246, 0.3);
      border-radius: 5px;
      padding: 2px 6px;
      font-size: 11px;
    }
    .ypsr-gun-link:hover {
      background: rgba(59, 130, 246, 0.28);
      color: #ffffff;
    }
  `;

  if (typeof GM_addStyle === 'function') {
    GM_addStyle(CSS);
  } else {
    const st = document.createElement('style');
    st.textContent = CSS;
    document.head.appendChild(st);
  }

  // ==================== 工具函数 ====================
  function normStickerKey(name) {
    let s = String(name || '').trim();
    for (const prefix of ['印花 | ', '印花| ', '印花 |', '印花|', 'Sticker | ', 'Sticker|']) {
      if (s.startsWith(prefix)) {
        s = s.slice(prefix.length).trim();
        break;
      }
    }
    s = s.replace(/（/g, '(').replace(/）/g, ')').replace(/｜/g, '|');
    s = s.split('|').map(p => p.trim()).join('|');
    return s.replace(/\s+/g, ' ').trim().toLowerCase();
  }

  function shortStickerName(name) {
    let s = String(name || '').trim();
    for (const prefix of ['印花 | ', '印花| ', '印花 |', '印花|', 'Sticker | ']) {
      if (s.startsWith(prefix)) {
        s = s.slice(prefix.length).trim();
        break;
      }
    }
    return s.length > 20 ? s.slice(0, 19) + '…' : s;
  }

  function fmtMoney(n) {
    if (!Number.isFinite(n)) return '--';
    return '¥' + (Math.abs(n) >= 1000 ? n.toLocaleString('zh-CN', { maximumFractionDigits: 1 }) : n.toFixed(n % 1 === 0 ? 0 : 1));
  }

  function escHtml(s) {
    return String(s || '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function getTemplateId() {
    try {
      return new URLSearchParams(window.location.search).get('templateId') || '';
    } catch (e) {
      return '';
    }
  }

  function isGoodsListPage() {
    return window.location.pathname.includes('/market/goods-list');
  }

  // ==================== 读取云端贴纸实时价目表 ====================
  function fetchStickerPrices(force = false) {
    const url = `${PRICE_API_URL}?_t=${Date.now()}`;
    const onData = (data) => {
      if (data && data.prices && typeof data.prices === 'object') {
        stickerDict = data.prices;
        stickerUpdatedAt = data.updatedAt || '';
        stickerCount = data.count || Object.keys(stickerDict).length;
        stickerGe100 = data.ge100Count || Object.values(stickerDict).filter(v => v >= 100).length;
        hotGunsMap = data.hotGuns || {};
        dictLoaded = true;
        renderGunQuickJump();
        scheduleApply(50);
      }
    };

    if (typeof GM_xmlhttpRequest === 'function') {
      GM_xmlhttpRequest({
        method: 'GET',
        url,
        headers: { 'Cache-Control': 'no-cache' },
        onload: (res) => {
          try {
            if (res.status >= 200 && res.status < 300) {
              onData(JSON.parse(res.responseText));
            }
          } catch (e) {
            console.warn('[YPSR] 解析贴纸价目表失败:', e);
          }
        },
        onerror: () => {
          fetch(url).then(r => r.json()).then(onData).catch(() => {});
        },
      });
    } else {
      fetch(url).then(r => r.json()).then(onData).catch(() => {});
    }
  }

  function lookupStickerPrice(rawName) {
    const k = normStickerKey(rawName);
    if (!k) return null;
    if (Object.prototype.hasOwnProperty.call(stickerDict, k)) {
      return Number(stickerDict[k]);
    }
    // 兼容部分名字中带/不带空格的细微差异
    const compact = k.replace(/\s+/g, '');
    for (const [dk, dv] of Object.entries(stickerDict)) {
      if (dk.replace(/\s+/g, '') === compact) return Number(dv);
    }
    return null;
  }

  // ==================== 纯被动读取页面已渲染数据（不发任何悠悠请求） ====================
  function getReactFiber(el) {
    if (!el) return null;
    const keys = Object.keys(el);
    const fk = keys.find(k => k.startsWith('__reactFiber$') || k.startsWith('__reactInternalInstance$'));
    return fk ? el[fk] : null;
  }

  function extractRowRecord(tr) {
    // 1. 尝试从 Ant Design Table Row 的 React Fiber 读取已渲染的 record
    let fiber = getReactFiber(tr);
    let record = null;
    for (let i = 0; i < 14 && fiber; i++) {
      const p = fiber.memoizedProps || fiber.pendingProps;
      if (p && p.record && typeof p.record === 'object' && ('price' in p.record || 'stickers' in p.record || 'commodityName' in p.record)) {
        record = p.record;
        break;
      }
      fiber = fiber.return;
    }

    let price = 0;
    let stickers = [];

    if (record) {
      price = parseFloat(record.price || record.leaseUnitPrice || 0) || 0;
      if (Array.isArray(record.stickers)) {
        stickers = record.stickers.map(st => ({
          name: st.Name || st.name || '',
          abrade: st.Abrade || st.abrade || '0%',
          imgUrl: st.ImgUrl || st.imgUrl || '',
        })).filter(x => x.name);
      }
    }

    // 2. 兜底：从 sticker-list 内每个贴纸图标节点的 Popover Fiber 读取已渲染的贴纸名称
    if (!stickers.length) {
      const stickerBox = tr.querySelector('[class*="sticker-list"]');
      if (stickerBox) {
        const items = stickerBox.querySelectorAll('[class*="wear-degree-item"]');
        items.forEach(item => {
          let f = getReactFiber(item);
          for (let i = 0; i < 10 && f; i++) {
            const p = f.memoizedProps || f.pendingProps;
            if (p && p.content && p.content.props && p.content.props.name) {
              stickers.push({
                name: p.content.props.name,
                abrade: p.content.props.abrade || '0%',
                imgUrl: p.content.props.imgUrl || '',
              });
              break;
            }
            f = f.return;
          }
        });
      }
    }

    // 3. 兜底：从 DOM 文本读取价格
    if (!(price > 0)) {
      const priceEl = tr.querySelector('[class*="price-box"]') || tr.querySelector('[class*="price-value"]');
      if (priceEl) {
        const m = (priceEl.textContent || '').replace(/,/g, '').match(/(\d+(?:\.\d+)?)/);
        if (m) price = parseFloat(m[1]) || 0;
      }
    }

    return { price, stickers };
  }

  function detectBasePrice(rowsData) {
    const tplId = getTemplateId();
    if (tplId && manualBaseByTpl[tplId] > 0) {
      return manualBaseByTpl[tplId];
    }
    // 1. 优先读取悠悠顶部参考底价（module-box1 里的 priceValue）
    const topPriceEls = document.querySelectorAll('[class*="module-box1"] [class*="priceValue"], [class*="priceInfo"] [class*="priceValue"]');
    for (const el of topPriceEls) {
      const m = (el.textContent || '').replace(/,/g, '').match(/(\d+(?:\.\d+)?)/);
      if (m) {
        const v = parseFloat(m[1]);
        if (v > 0) {
          if (tplId) {
            basePriceCache[tplId] = v;
            saveJson(BASE_PRICE_CACHE_KEY, basePriceCache);
          }
          return v;
        }
      }
    }
    // 2. 其次用缓存的本皮肤历史最低底价（翻页或勾“有印花”时防止底价漂移）
    const rowMin = rowsData.reduce((acc, r) => (r.price > 0 && r.price < acc ? r.price : acc), Infinity);
    const cached = tplId ? Number(basePriceCache[tplId] || 0) : 0;
    if (cached > 0) {
      if (Number.isFinite(rowMin) && rowMin < cached) {
        basePriceCache[tplId] = rowMin;
        saveJson(BASE_PRICE_CACHE_KEY, basePriceCache);
        return rowMin;
      }
      return cached;
    }
    if (Number.isFinite(rowMin) && rowMin > 0) {
      if (tplId) {
        basePriceCache[tplId] = rowMin;
        saveJson(BASE_PRICE_CACHE_KEY, basePriceCache);
      }
      return rowMin;
    }
    return 0;
  }

  // ==================== 悬浮控制条 UI ====================
  let selectedQuickGun = 'AK-47';

  function ensureBar() {
    if (!isGoodsListPage()) {
      const existing = document.getElementById('ypsr-bar');
      if (existing) existing.style.display = 'none';
      return null;
    }
    let bar = document.getElementById('ypsr-bar');
    if (bar) {
      bar.style.display = '';
      return bar;
    }
    bar = document.createElement('div');
    bar.id = 'ypsr-bar';
    if (prefs.collapsed) bar.classList.add('collapsed');
    bar.innerHTML = `
      <div class="ypsr-head" id="ypsrHeadToggle" title="点击收起/展开">
        <div class="ypsr-title">🎯 悠悠贴纸枪雷达 <span id="ypsrHeadBadge" class="ypsr-muted"></span></div>
        <span id="ypsrToggleIcon" class="ypsr-muted">${prefs.collapsed ? '展开 ▲' : '收起 ▼'}</span>
      </div>
      <div class="ypsr-body">
        <div class="ypsr-row">
          <button type="button" class="ypsr-btn ${prefs.onlyHigh ? 'active' : ''}" id="ypsrOnlyHighBtn">
            ${prefs.onlyHigh ? '✅ 只看高价贴纸枪：已开启' : '🔍 一键只看高价贴纸枪'}
          </button>
          <select class="ypsr-select" id="ypsrThresholdMode" title="判断方式">
            <option value="any" ${prefs.thresholdMode === 'any' ? 'selected' : ''}>单张贴纸 ≥</option>
            <option value="sum" ${prefs.thresholdMode === 'sum' ? 'selected' : ''}>贴纸总价 ≥</option>
          </select>
          <select class="ypsr-select" id="ypsrMinPrice" title="高价门槛">
            <option value="50" ${prefs.minPrice === 50 ? 'selected' : ''}>¥50</option>
            <option value="100" ${prefs.minPrice === 100 ? 'selected' : ''}>¥100</option>
            <option value="300" ${prefs.minPrice === 300 ? 'selected' : ''}>¥300</option>
            <option value="500" ${prefs.minPrice === 500 ? 'selected' : ''}>¥500</option>
            <option value="1000" ${prefs.minPrice === 1000 ? 'selected' : ''}>¥1000</option>
          </select>
        </div>

        <div class="ypsr-row">
          <span class="ypsr-muted">本页重排：</span>
          <select class="ypsr-select" id="ypsrSortMode" style="flex:1;">
            <option value="default" ${prefs.sortMode === 'default' ? 'selected' : ''}>悠悠默认顺序</option>
            <option value="spAsc" ${prefs.sortMode === 'spAsc' ? 'selected' : ''}>吃贴率 SP% 从低到高（捡漏优先）</option>
            <option value="overpayAsc" ${prefs.sortMode === 'overpayAsc' ? 'selected' : ''}>与底价差额最小优先</option>
            <option value="priceAsc" ${prefs.sortMode === 'priceAsc' ? 'selected' : ''}>枪皮标价从低到高</option>
            <option value="stickerDesc" ${prefs.sortMode === 'stickerDesc' ? 'selected' : ''}>贴纸总价从高到低</option>
          </select>
        </div>

        <div class="ypsr-row">
          <span class="ypsr-muted">枪皮底价(¥)：</span>
          <input type="number" step="0.1" min="0" class="ypsr-input" id="ypsrBaseInput" placeholder="自动识别" />
          <button type="button" class="ypsr-btn" id="ypsrResetBaseBtn" title="恢复自动识别底价">自动</button>
          <button type="button" class="ypsr-btn" id="ypsrRefreshDictBtn" title="拉取最新贴纸价目表">🔄 刷价目</button>
        </div>

        <div class="ypsr-stat" id="ypsrStatBox">正在读取当前页在售列表与贴纸价目表...</div>
        <div class="ypsr-tip" id="ypsrHintBox" style="display:none;"></div>

        <div class="ypsr-guns-drawer" id="ypsrGunsDrawer" style="display:none;">
          <div class="ypsr-row" style="justify-content:space-between;">
            <span class="ypsr-muted">🔫 热门 10 枪直达换页：</span>
            <select class="ypsr-select" id="ypsrQuickGunSelect"></select>
          </div>
          <div class="ypsr-gun-links" id="ypsrQuickGunLinks"></div>
        </div>

        <div class="ypsr-muted" id="ypsrFooterInfo" style="display:flex;justify-content:space-between;">
          <span>价目库加载中...</span>
          <a href="https://xgod.dpdns.org/" target="_blank" rel="noopener" style="color:#38bdf8;text-decoration:none;">打开行情站 ↗</a>
        </div>
      </div>
    `;
    document.body.appendChild(bar);

    // 绑定事件
    bar.querySelector('#ypsrHeadToggle').addEventListener('click', () => {
      prefs.collapsed = !prefs.collapsed;
      bar.classList.toggle('collapsed', prefs.collapsed);
      bar.querySelector('#ypsrToggleIcon').textContent = prefs.collapsed ? '展开 ▲' : '收起 ▼';
      saveJson(STORAGE_KEY, prefs);
    });

    bar.querySelector('#ypsrOnlyHighBtn').addEventListener('click', () => {
      prefs.onlyHigh = !prefs.onlyHigh;
      saveJson(STORAGE_KEY, prefs);
      const btn = bar.querySelector('#ypsrOnlyHighBtn');
      btn.classList.toggle('active', prefs.onlyHigh);
      btn.textContent = prefs.onlyHigh ? '✅ 只看高价贴纸枪：已开启' : '🔍 一键只看高价贴纸枪';
      applyToPage();
    });

    bar.querySelector('#ypsrThresholdMode').addEventListener('change', (e) => {
      prefs.thresholdMode = e.target.value;
      saveJson(STORAGE_KEY, prefs);
      applyToPage();
    });

    bar.querySelector('#ypsrMinPrice').addEventListener('change', (e) => {
      prefs.minPrice = Number(e.target.value) || 100;
      saveJson(STORAGE_KEY, prefs);
      applyToPage();
    });

    bar.querySelector('#ypsrSortMode').addEventListener('change', (e) => {
      prefs.sortMode = e.target.value;
      saveJson(STORAGE_KEY, prefs);
      applyToPage();
    });

    bar.querySelector('#ypsrBaseInput').addEventListener('input', (e) => {
      const v = parseFloat(e.target.value);
      const tpl = getTemplateId();
      if (tpl) {
        if (v > 0) manualBaseByTpl[tpl] = v;
        else delete manualBaseByTpl[tpl];
      }
      applyToPage();
    });

    bar.querySelector('#ypsrResetBaseBtn').addEventListener('click', () => {
      const tpl = getTemplateId();
      if (tpl) {
        delete manualBaseByTpl[tpl];
        delete basePriceCache[tpl];
        saveJson(BASE_PRICE_CACHE_KEY, basePriceCache);
      }
      bar.querySelector('#ypsrBaseInput').value = '';
      applyToPage();
    });

    bar.querySelector('#ypsrRefreshDictBtn').addEventListener('click', () => {
      const btn = bar.querySelector('#ypsrRefreshDictBtn');
      btn.textContent = '⏳ 刷新中';
      fetchStickerPrices(true);
      setTimeout(() => { btn.textContent = '🔄 刷价目'; }, 1000);
    });

    bar.querySelector('#ypsrQuickGunSelect').addEventListener('change', (e) => {
      selectedQuickGun = e.target.value;
      renderGunQuickJumpLinks();
    });

    renderGunQuickJump();
    return bar;
  }

  function renderGunQuickJump() {
    const drawer = document.getElementById('ypsrGunsDrawer');
    const sel = document.getElementById('ypsrQuickGunSelect');
    if (!drawer || !sel) return;
    const gunNames = Object.keys(hotGunsMap || {}).filter(k => (hotGunsMap[k] || []).length > 0);
    if (!gunNames.length) {
      drawer.style.display = 'none';
      return;
    }
    drawer.style.display = '';
    if (!gunNames.includes(selectedQuickGun)) selectedQuickGun = gunNames[0];
    sel.innerHTML = gunNames.map(g => `<option value="${escHtml(g)}" ${g === selectedQuickGun ? 'selected' : ''}>${escHtml(g)} (${hotGunsMap[g].length})</option>`).join('');
    renderGunQuickJumpLinks();
  }

  function renderGunQuickJumpLinks() {
    const box = document.getElementById('ypsrQuickGunLinks');
    if (!box) return;
    const list = (hotGunsMap && hotGunsMap[selectedQuickGun]) || [];
    box.innerHTML = list.slice(0, 8).map(item => {
      const shortName = item.n.replace(/^[^|]+\|\s*/, '');
      const href = `https://www.youpin898.com/market/goods-list?listType=10&templateId=${item.y}&gameId=730`;
      return `<a class="ypsr-gun-link" href="${href}" title="${escHtml(item.n)}">${escHtml(shortName)} · ¥${item.p}</a>`;
    }).join('');
  }

  // ==================== 主渲染：标注行 + 过滤 + 重排 ====================
  function applyToPage() {
    if (!isGoodsListPage()) {
      ensureBar();
      return;
    }
    const bar = ensureBar();
    if (!bar) return;

    isApplying = true;
    try {
      const tbody = document.querySelector('.ant-table-tbody');
      const rows = tbody ? Array.from(tbody.querySelectorAll('tr.ant-table-row')) : [];

      const rowsData = rows.map((tr, idx) => {
        if (!tr.dataset.ypsrOrigIdx) tr.dataset.ypsrOrigIdx = String(idx);
        const info = extractRowRecord(tr);
        const analyzedStickers = info.stickers.map(st => {
          const p = lookupStickerPrice(st.name);
          const wearNum = parseFloat(String(st.abrade || '0').replace('%', '')) || 0;
          return { ...st, price: p, wearNum };
        });
        const stickerSum = analyzedStickers.reduce((acc, s) => acc + (s.price > 0 ? s.price : 0), 0);
        const maxSticker = analyzedStickers.reduce((acc, s) => Math.max(acc, s.price > 0 ? s.price : 0), 0);
        const hasAnySticker = analyzedStickers.length > 0;
        const meetsHigh = prefs.thresholdMode === 'sum'
          ? stickerSum >= prefs.minPrice
          : maxSticker >= prefs.minPrice;

        return {
          tr,
          origIdx: Number(tr.dataset.ypsrOrigIdx || idx),
          price: info.price,
          stickers: analyzedStickers,
          stickerSum,
          maxSticker,
          hasAnySticker,
          meetsHigh,
        };
      });

      const basePrice = detectBasePrice(rowsData);
      const baseInput = bar.querySelector('#ypsrBaseInput');
      if (baseInput && document.activeElement !== baseInput && basePrice > 0) {
        baseInput.value = Number(basePrice).toFixed(2);
      }

      let hitCount = 0;
      let anyStickerCount = 0;
      let bestSp = Infinity;

      rowsData.forEach(r => {
        if (r.hasAnySticker) anyStickerCount++;
        const overpay = basePrice > 0 && r.price > 0 ? r.price - basePrice : null;
        const spPct = (overpay !== null && r.stickerSum > 0) ? (overpay / r.stickerSum) * 100 : null;
        r.overpay = overpay;
        r.spPct = spPct;

        if (r.meetsHigh) {
          hitCount++;
          if (spPct !== null && spPct < bestSp) bestSp = spPct;
        }

        // 1. 高亮 / 隐藏控制
        r.tr.classList.toggle('ypsr-row-hit', r.meetsHigh);
        r.tr.classList.toggle('ypsr-row-hidden', prefs.onlyHigh && !r.meetsHigh);

        // 2. 在贴纸列下方注入每张贴纸实时价格芯片
        const stickerCell = r.tr.querySelector('[class*="sticker-list"]')?.parentElement;
        if (stickerCell) {
          let tagBox = stickerCell.querySelector('.ypsr-sticker-tags');
          if (!r.hasAnySticker) {
            if (tagBox) tagBox.remove();
          } else {
            if (!tagBox) {
              tagBox = document.createElement('div');
              tagBox.className = 'ypsr-sticker-tags';
              stickerCell.appendChild(tagBox);
            }
            tagBox.innerHTML = r.stickers.map(st => {
              const pTxt = st.price !== null ? fmtMoney(st.price) : '低价/未收录';
              const isUltra = st.price !== null && st.price >= 1000;
              const isHigh = st.price !== null && st.price >= prefs.minPrice;
              const cls = ['ypsr-stag', isUltra ? 'ultra' : (isHigh ? 'high' : ''), st.wearNum > 0 ? 'scraped' : ''].filter(Boolean).join(' ');
              const icon = isUltra ? '💎' : (isHigh ? '⭐' : '');
              const wearTxt = st.wearNum > 0 ? ` 刮${st.wearNum}%` : '';
              return `<span class="${cls}" title="${escHtml(st.name)} | 市价 ${pTxt} | 磨损 ${escHtml(st.abrade)}">${icon}${escHtml(shortStickerName(st.name))} ${pTxt}${wearTxt}</span>`;
            }).join('');
          }
        }

        // 3. 在价格列下方注入 贴纸总值 / 溢价 / SP% 吃贴率
        const priceCell = (r.tr.querySelector('[class*="price-box"]') || r.tr.querySelector('[class*="price-value"]'))?.parentElement;
        if (priceCell) {
          let metaBox = priceCell.querySelector('.ypsr-price-meta');
          if (!r.hasAnySticker || !(r.stickerSum > 0)) {
            if (metaBox) metaBox.remove();
          } else {
            if (!metaBox) {
              metaBox = document.createElement('div');
              metaBox.className = 'ypsr-price-meta';
              priceCell.appendChild(metaBox);
            }
            let spHtml = '';
            if (spPct !== null) {
              let pillCls = 'ypsr-sp-high';
              let pillLabel = `⚠️ SP ${spPct.toFixed(1)}%`;
              if (overpay <= 0) {
                pillCls = 'ypsr-sp-free';
                pillLabel = `🔥 零溢价白嫖`;
              } else if (spPct <= 5) {
                pillCls = 'ypsr-sp-steal';
                pillLabel = `🔥 捡漏 SP ${spPct.toFixed(1)}%`;
              } else if (spPct <= 12) {
                pillCls = 'ypsr-sp-good';
                pillLabel = `✅ 划算 SP ${spPct.toFixed(1)}%`;
              } else if (spPct <= 22) {
                pillCls = 'ypsr-sp-mid';
                pillLabel = `⚖️ SP ${spPct.toFixed(1)}%`;
              }
              spHtml = `<span class="ypsr-sp-pill ${pillCls}">${pillLabel}</span>`;
            }
            const opTxt = overpay !== null ? `溢价 ${overpay >= 0 ? '+' : ''}${fmtMoney(overpay)}` : '';
            metaBox.innerHTML = `
              <div style="color:#64748b;">贴纸总值 <strong style="color:#0f172a;">${fmtMoney(r.stickerSum)}</strong></div>
              ${opTxt ? `<div style="color:#64748b;">${opTxt}</div>` : ''}
              ${spHtml}
            `;
          }
        }
      });

      // 4. 仅对当前页面已加载的 tbody 行做客户端排序（绝不发额外请求）
      if (tbody && rowsData.length > 1) {
        const sorted = [...rowsData].sort((a, b) => {
          if (prefs.sortMode === 'default') return a.origIdx - b.origIdx;
          if (prefs.sortMode === 'spAsc') {
            const sa = a.spPct !== null ? a.spPct : 999999;
            const sb = b.spPct !== null ? b.spPct : 999999;
            return sa - sb || b.stickerSum - a.stickerSum;
          }
          if (prefs.sortMode === 'overpayAsc') {
            const oa = a.overpay !== null ? a.overpay : 999999;
            const ob = b.overpay !== null ? b.overpay : 999999;
            return oa - ob || b.stickerSum - a.stickerSum;
          }
          if (prefs.sortMode === 'priceAsc') {
            return (a.price || 999999) - (b.price || 999999);
          }
          if (prefs.sortMode === 'stickerDesc') {
            return b.stickerSum - a.stickerSum || (a.price || 999999) - (b.price || 999999);
          }
          return a.origIdx - b.origIdx;
        });

        let needReorder = false;
        const currentDomRows = Array.from(tbody.querySelectorAll('tr.ant-table-row'));
        for (let i = 0; i < sorted.length; i++) {
          if (currentDomRows[i] !== sorted[i].tr) {
            needReorder = true;
            break;
          }
        }
        if (needReorder) {
          sorted.forEach(item => tbody.appendChild(item.tr));
        }
      }

      // 5. 更新悬浮条统计和提示
      const headBadge = bar.querySelector('#ypsrHeadBadge');
      if (headBadge) headBadge.textContent = hitCount > 0 ? `(本页命中 ${hitCount} 把)` : '';

      const statBox = bar.querySelector('#ypsrStatBox');
      if (statBox) {
        const spNote = Number.isFinite(bestSp) ? ` · 最优 <strong>${bestSp <= 0 ? '0%白嫖' : bestSp.toFixed(1) + '% SP'}</strong>` : '';
        statBox.innerHTML = `本页共 <strong>${rowsData.length}</strong> 把 · 带印花 <strong>${anyStickerCount}</strong> 把 · 达标高价贴纸枪 <strong>${hitCount}</strong> 把${spNote}`;
      }

      const hintBox = bar.querySelector('#ypsrHintBox');
      if (hintBox) {
        if (rowsData.length > 0 && anyStickerCount <= 2) {
          hintBox.style.display = '';
          hintBox.textContent = '💡 提示：建议在上方悠悠筛选里点一下【印花 → 有印花】，这样整页都会变成带贴纸的枪，再开「一键只看高价贴纸枪」刷起来飞快！';
        } else if (prefs.onlyHigh && rowsData.length > 0 && hitCount === 0) {
          hintBox.style.display = '';
          hintBox.textContent = `当前页暂无达到 ≥¥${prefs.minPrice} 门槛的贴纸枪（已隐藏普通行），请点下一页继续翻或调低门槛。`;
        } else {
          hintBox.style.display = 'none';
        }
      }

      const footer = bar.querySelector('#ypsrFooterInfo');
      if (footer) {
        footer.firstElementChild.textContent = dictLoaded
          ? `贴纸价目库 ${stickerCount} 张 (≥¥100共${stickerGe100}张) · ${stickerUpdatedAt.slice(5, 16)}`
          : '正在加载贴纸实时价目库...';
      }
    } finally {
      setTimeout(() => { isApplying = false; }, 30);
    }
  }

  function scheduleApply(delay = 200) {
    if (applyTimer) clearTimeout(applyTimer);
    applyTimer = setTimeout(applyToPage, delay);
  }

  // ==================== 启动监听（兼容 SPA 切页与翻页） ====================
  const observer = new MutationObserver((mutations) => {
    if (isApplying) return;
    for (const m of mutations) {
      const target = m.target;
      if (target && target.closest && (target.closest('#ypsr-bar') || target.closest('.ypsr-sticker-tags') || target.closest('.ypsr-price-meta'))) {
        continue;
      }
      scheduleApply(220);
      break;
    }
  });

  function init() {
    fetchStickerPrices(false);
    ensureBar();
    scheduleApply(500);
    observer.observe(document.body, { childList: true, subtree: true });

    // 监听 React Router SPA 切页
    setInterval(() => {
      if (window.location.href !== lastUrl) {
        lastUrl = window.location.href;
        ensureBar();
        scheduleApply(400);
      }
    }, 800);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
