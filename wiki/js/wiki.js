/* ==========================================================
   wiki.js —— Airport Canvas 操作教程主逻辑
   职责：读取 manifest → 渲染侧边栏 → hash 路由 → 载入 MD 并渲染
        → 生成右侧目录与滚动高亮 → 面包屑 / 上下页 / 图片放大
        → 接入全文搜索 → 移动端抽屉
   ========================================================== */
(function () {
  'use strict';

  var MANIFEST_URL = 'md/manifest.json';
  var HOME = { id: 'home', title: '教程首页', file: 'home.md', _group: '' };

  var articleEl   = document.getElementById('article');
  var sidebarEl   = document.getElementById('sidebar');
  var sidebarNav  = document.getElementById('sidebarNav');
  var breadcrumbEl = document.getElementById('breadcrumb');
  var pagerEl     = document.getElementById('pager');
  var tocNav      = document.getElementById('tocNav');
  var tocAside    = document.getElementById('tocAside');
  var searchInput = document.getElementById('searchInput');
  var searchBox   = document.getElementById('searchResults');
  var menuBtn     = document.getElementById('menuBtn');
  var tocBtn      = document.getElementById('tocBtn');
  var overlay     = document.getElementById('overlay');
  var zoom        = document.getElementById('zoom');
  var zoomImg     = document.getElementById('zoomImg');
  var zoomClose   = document.getElementById('zoomClose');

  var flat = [];            // 全量顺序列表（含首页），用于上下页
  var docMap = {};          // id -> item
  var currentId = null;      // 当前文档 id
  var tocHeadings = [];      // 当前页参与目录的标题元素
  var tocLinks = [];         // 目录 <a>
  var pendingAnchor = null;  // 载入完成后需滚动到的锚点

  /* ---------------- 工具函数 ---------------- */
  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function escapeRegExp(s) {
    return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }

  function topbarHeight() {
    var bar = document.querySelector('.wiki-topbar');
    return bar ? (bar.offsetHeight || 60) : 60;
  }

  function fetchText(url) {
    return fetch(url).then(function (r) {
      if (!r.ok) throw new Error('无法加载 ' + url + '（HTTP ' + r.status + '）');
      return r.text();
    });
  }

  /* ---------------- 初始化 ---------------- */
  function init() {
    fetch(MANIFEST_URL)
      .then(function (r) {
        if (!r.ok) throw new Error('无法加载 ' + MANIFEST_URL);
        return r.json();
      })
      .then(function (manifest) {
        buildIndex(manifest);
        renderSidebar(manifest);
        bindGlobalEvents();
        routeFromHash(true);
      })
      .catch(function (err) {
        articleEl.innerHTML =
          '<div class="wiki-error">教程清单加载失败：' + escapeHtml(err.message) +
          '<br>请确认通过本地服务器（如 python -m http.server）访问本页面。</div>';
      });
  }

  function buildIndex(manifest) {
    flat = [HOME];
    docMap[HOME.id] = HOME;
    (manifest.groups || []).forEach(function (g) {
      (g.items || []).forEach(function (it) {
        it._group = g.label || '';
        flat.push(it);
        docMap[it.id] = it;
      });
    });
    document.title = (manifest.title || 'Airport Canvas 操作教程');
  }

  function renderSidebar(manifest) {
    var html = '<div class="sidebar-group"><ul>' +
      '<li><a href="#home" data-id="home">🏠 教程首页</a></li></ul></div>';
    (manifest.groups || []).forEach(function (g) {
      html += '<div class="sidebar-group">' +
        '<p class="sidebar-group__label">' + escapeHtml(g.label || '') + '</p><ul>';
      (g.items || []).forEach(function (it) {
        html += '<li><a href="#' + escapeHtml(it.id) + '" data-id="' + escapeHtml(it.id) + '">' +
          escapeHtml(it.title) + '</a></li>';
      });
      html += '</ul></div>';
    });
    sidebarNav.innerHTML = html;

    sidebarNav.addEventListener('click', function (e) {
      var a = e.target.closest('a[data-id]');
      if (a) closeDrawers();
    });
  }

  /* ---------------- 路由 ---------------- */
  function routeFromHash(initial) {
    var raw = decodeURIComponent((location.hash || '').replace(/^#/, ''));
    if (!raw) { raw = HOME.id; }

    if (docMap[raw]) {
      loadDoc(raw, initial);
    } else if (currentId) {
      // 页内锚点
      scrollToAnchor(raw);
    } else {
      loadDoc(HOME.id, initial);
    }
  }

  function loadDoc(id, initial) {
    var item = docMap[id];
    if (!item) { id = HOME.id; item = HOME; }

    var wasSame = (currentId === id);
    currentId = id;
    setActiveSidebar(id);
    renderBreadcrumb(item);
    renderPager(item);

    if (wasSame && !pendingAnchor) {
      window.scrollTo({ top: 0, behavior: initial ? 'auto' : 'smooth' });
      return;
    }

    articleEl.innerHTML = '<p class="wiki-loading">正在加载「' + escapeHtml(item.title) + '」…</p>';
    tocHeadings = []; tocLinks = [];
    tocNav.innerHTML = '<p class="wiki-toc__empty">加载中…</p>';

    fetchText('md/' + item.file)
      .then(function (md) {
        if (currentId !== id) return; // 已被更新的导航取代
        renderMarkdown(md, item);
        if (pendingAnchor) {
          var a = pendingAnchor; pendingAnchor = null;
          setTimeout(function () { scrollToAnchor(a); }, 60);
        } else {
          window.scrollTo({ top: 0, behavior: 'auto' });
        }
      })
      .catch(function (err) {
        articleEl.innerHTML = '<div class="wiki-error">内容加载失败：' + escapeHtml(err.message) + '</div>';
      });
  }

  /* ---------------- Markdown 渲染 ---------------- */
  function renderMarkdown(md, item) {
    if (typeof marked === 'undefined' || !marked.parse) {
      articleEl.innerHTML = '<div class="wiki-error">Markdown 渲染库（marked.js）未能加载，请检查网络后刷新页面。</div>';
      return;
    }

    var html = marked.parse(md);
    articleEl.innerHTML = html;

    // 修正相对图片路径：MD 位于 md/ 目录，页面位于根目录
    articleEl.querySelectorAll('img').forEach(function (img) {
      var src = img.getAttribute('src') || '';
      if (src.indexOf('../assets/') === 0) {
        img.setAttribute('src', src.replace(/^\.\.\//, ''));
      }
      img.setAttribute('loading', img.getAttribute('loading') || 'lazy');
    });

    // 外部链接新窗口打开
    articleEl.querySelectorAll('a[href]').forEach(function (a) {
      var href = a.getAttribute('href') || '';
      if (/^https?:\/\//i.test(href)) {
        a.setAttribute('target', '_blank');
        a.setAttribute('rel', 'noopener');
      }
    });

    document.title = item.title + ' · Airport Canvas 操作教程';

    buildToc();
  }

  /* ---------------- 右侧目录 ---------------- */
  function buildToc() {
    tocHeadings = [];
    tocLinks = [];
    var nodes = articleEl.querySelectorAll('h2, h3');
    var html = '';
    var n = 0;

    nodes.forEach(function (h) {
      // 跳过提示框/侧栏/卡片内的标题
      if (h.closest('.update-v12, aside, .home-cards, .home-actions')) return;
      var text = (h.textContent || '').trim();
      if (!text) return;

      var hid = h.id || ('sec-' + (n++));
      h.id = hid;
      var lv = (h.tagName === 'H3') ? 'lv3' : 'lv2';
      html += '<a href="#' + escapeHtml(hid) + '" class="' + lv + '" data-target="' +
        escapeHtml(hid) + '">' + escapeHtml(text) + '</a>';

      tocHeadings.push(h);
    });

    if (!html) {
      tocNav.innerHTML = '<p class="wiki-toc__empty">本页暂无分节</p>';
      return;
    }

    tocNav.innerHTML = html;
    tocLinks = Array.prototype.slice.call(tocNav.querySelectorAll('a'));

    tocLinks.forEach(function (a) {
      a.addEventListener('click', function (e) {
        e.preventDefault();
        var targetId = a.getAttribute('data-target');
        var el = document.getElementById(targetId);
        if (!el) return;
        el.scrollIntoView({ behavior: 'smooth', block: 'start' });
        history.replaceState(null, '', '#' + targetId);
        setTocActive(tocLinks.indexOf(a));
        closeDrawers();
      });
    });

    updateTocActive();
  }

  function setTocActive(idx) {
    tocLinks.forEach(function (a, i) {
      a.classList.toggle('active', i === idx);
    });
  }

  function updateTocActive() {
    if (!tocHeadings.length) return;
    var offset = topbarHeight() + 24;
    var idx = 0;
    for (var i = 0; i < tocHeadings.length; i++) {
      if (tocHeadings[i].getBoundingClientRect().top - offset <= 1) idx = i;
      else break;
    }
    if (window.innerHeight + window.scrollY >= document.body.scrollHeight - 6) {
      idx = tocHeadings.length - 1;
    }
    setTocActive(idx);
  }

  /* ---------------- 面包屑 / 上下页 ---------------- */
  function renderBreadcrumb(item) {
    var html = '<a href="#home">首页</a>';
    if (item.id !== HOME.id) {
      if (item._group) html += ' <span>›</span> ' + escapeHtml(item._group);
      html += ' <span>›</span> <span>' + escapeHtml(item.title) + '</span>';
    }
    breadcrumbEl.innerHTML = html;
  }

  function renderPager(item) {
    var i = flat.indexOf(item);
    var prev = i > 0 ? flat[i - 1] : null;
    var next = (i >= 0 && i < flat.length - 1) ? flat[i + 1] : null;
    var html = '';
    html += prev
      ? '<a class="prev" href="#' + escapeHtml(prev.id) + '">← 上一页<b>' + escapeHtml(prev.title) + '</b></a>'
      : '<a class="prev" style="visibility:hidden"></a>';
    html += next
      ? '<a class="next" href="#' + escapeHtml(next.id) + '">下一页 →<b>' + escapeHtml(next.title) + '</b></a>'
      : '<a class="next" style="visibility:hidden"></a>';
    pagerEl.innerHTML = html;
  }

  function setActiveSidebar(id) {
    sidebarNav.querySelectorAll('a[data-id]').forEach(function (a) {
      a.classList.toggle('active', a.getAttribute('data-id') === id);
    });
  }

  /* ---------------- 锚点滚动 ---------------- */
  function scrollToAnchor(name) {
    if (!name) return;
    var el = document.getElementById(name);
    if (!el) return;
    el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  /* ---------------- 全局事件 ---------------- */
  function bindGlobalEvents() {
    window.addEventListener('hashchange', function () { routeFromHash(false); });

    // 正文内锚点：非文档 id 的锚点自行处理，避免整页跳转
    articleEl.addEventListener('click', function (e) {
      var a = e.target.closest('a[href^="#"]');
      if (a) {
        var raw = decodeURIComponent((a.getAttribute('href') || '').replace(/^#/, ''));
        if (raw && !docMap[raw]) {
          e.preventDefault();
          scrollToAnchor(raw);
          history.replaceState(null, '', '#' + raw);
        }
        return;
      }
      // 图片放大
      var shot = e.target.closest('.shot-image');
      if (shot) {
        var img = shot.querySelector('img');
        if (img) { e.preventDefault(); openZoom(img.getAttribute('src'), img.getAttribute('alt')); }
      }
    });

    // 滚动高亮
    var ticking = false;
    window.addEventListener('scroll', function () {
      if (ticking) return;
      ticking = true;
      requestAnimationFrame(function () { updateTocActive(); ticking = false; });
    }, { passive: true });

    // 图片放大
    zoomClose.addEventListener('click', function () { zoom.close(); });
    zoom.addEventListener('click', function (e) { if (e.target === zoom) zoom.close(); });
    zoom.addEventListener('close', function () { zoomImg.removeAttribute('src'); });

    // 移动端抽屉
    menuBtn.addEventListener('click', function () { toggleDrawer(sidebarEl); });
    tocBtn.addEventListener('click', function () { toggleDrawer(tocAside); });
    overlay.addEventListener('click', closeDrawers);

    bindSearch();
  }

  function openZoom(src, alt) {
    if (!src) return;
    zoomImg.setAttribute('src', src);
    zoomImg.setAttribute('alt', alt || '');
    if (typeof zoom.showModal === 'function') zoom.showModal();
    else zoom.setAttribute('open', '');
  }

  function toggleDrawer(el) {
    var willOpen = !el.classList.contains('open');
    closeDrawers();
    if (willOpen) { el.classList.add('open'); overlay.classList.add('show'); }
  }

  function closeDrawers() {
    sidebarEl.classList.remove('open');
    tocAside.classList.remove('open');
    overlay.classList.remove('show');
  }

  /* ---------------- 搜索 ---------------- */
  function bindSearch() {
    if (!searchInput || !searchBox) return;
    if (window.WikiSearch && WikiSearch.load) WikiSearch.load();

    var timer = null;
    var items = [];
    var activeIdx = -1;

    function closeResults() {
      searchBox.hidden = true;
      searchBox.innerHTML = '';
      items = []; activeIdx = -1;
    }

    function highlight(text, terms) {
      var safe = escapeHtml(text);
      if (!terms.length) return safe;
      var re = new RegExp('(' + terms.map(escapeRegExp).join('|') + ')', 'gi');
      return safe.replace(re, '<mark>$1</mark>');
    }

    function run() {
      var q = (searchInput.value || '').trim();
      if (!q) { closeResults(); return; }
      var terms = q.toLowerCase().split(/\s+/).filter(Boolean);
      var results = window.WikiSearch ? WikiSearch.query(q) : [];

      if (!results.length) {
        searchBox.hidden = false;
        searchBox.innerHTML = '<div class="search-empty">未找到与「' + escapeHtml(q) + '」相关的内容</div>';
        items = []; activeIdx = -1;
        return;
      }

      var html = '<div class="search-count">找到 ' + results.length + ' 条结果</div>';
      results.forEach(function (r, i) {
        html += '<a class="search-item" href="#' + escapeHtml(r.id) + '" data-index="' + i + '">' +
          '<div class="search-item__title">' + escapeHtml(r.title) + '</div>' +
          '<div class="search-item__snippet">' + highlight(r.snippet || '', terms) + '</div>' +
          '</a>';
      });
      searchBox.innerHTML = html;
      searchBox.hidden = false;
      items = Array.prototype.slice.call(searchBox.querySelectorAll('.search-item'));
      activeIdx = -1;
    }

    function moveActive(delta) {
      if (!items.length) return;
      activeIdx = (activeIdx + delta + items.length) % items.length;
      items.forEach(function (el, i) { el.classList.toggle('active', i === activeIdx); });
      items[activeIdx].scrollIntoView({ block: 'nearest' });
    }

    searchInput.addEventListener('input', function () {
      clearTimeout(timer);
      timer = setTimeout(run, 120);
    });

    searchInput.addEventListener('focus', function () {
      if ((searchInput.value || '').trim()) run();
    });

    searchInput.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown') { e.preventDefault(); moveActive(1); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); moveActive(-1); }
      else if (e.key === 'Enter') {
        if (activeIdx >= 0 && items[activeIdx]) { items[activeIdx].click(); }
        else if (items.length) { items[0].click(); }
      } else if (e.key === 'Escape') { closeResults(); searchInput.blur(); }
    });

    searchBox.addEventListener('click', function (e) {
      var a = e.target.closest('.search-item');
      if (a) { closeResults(); closeDrawers(); searchInput.blur(); }
    });

    document.addEventListener('click', function (e) {
      if (!searchBox.hidden && !e.target.closest('.wiki-search')) closeResults();
    });

    // Ctrl+K / Ctrl+/ 聚焦搜索
    document.addEventListener('keydown', function (e) {
      if ((e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K')) {
        e.preventDefault();
        searchInput.focus();
        searchInput.select();
      }
    });
  }

  /* ---------------- 启动 ---------------- */
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
