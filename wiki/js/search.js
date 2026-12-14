/* ==========================================================
   search.js —— 教程全文搜索
   读取 md/search-index.json（构建时生成），提供关键词检索。
   ========================================================== */
window.WikiSearch = (function () {
  'use strict';

  var index = null;
  var loading = null;

  function load() {
    if (index) return Promise.resolve(index);
    if (loading) return loading;
    loading = fetch('md/search-index.json')
      .then(function (r) {
        if (!r.ok) throw new Error('search-index.json 加载失败');
        return r.json();
      })
      .then(function (list) { index = list || []; return index; })
      .catch(function () { index = []; return index; });
    return loading;
  }

  function snippet(text, terms) {
    var low = text.toLowerCase();
    var idx = -1;
    for (var i = 0; i < terms.length; i++) {
      var p = low.indexOf(terms[i]);
      if (p >= 0) { idx = p; break; }
    }
    if (idx < 0) idx = 0;
    var start = Math.max(0, idx - 28);
    var end = Math.min(text.length, idx + 96);
    return (start > 0 ? '…' : '') + text.slice(start, end) + (end < text.length ? '…' : '');
  }

  function query(q) {
    q = (q || '').trim();
    if (!q || !index) return [];
    var terms = q.toLowerCase().split(/\s+/).filter(Boolean);
    if (!terms.length) return [];

    var out = [];
    index.forEach(function (doc) {
      var text = (doc.text || '').toLowerCase();
      var title = (doc.title || '').toLowerCase();
      var score = 0;
      for (var i = 0; i < terms.length; i++) {
        var t = terms[i];
        var inTitle = title.indexOf(t) >= 0;
        var inText = text.indexOf(t) >= 0;
        if (!inTitle && !inText) return; // 必须全部命中
        score += inTitle ? 6 : 2;
      }
      if (title.indexOf(terms[0]) >= 0) score += 3;

      var count = 0, pos = 0;
      while ((pos = text.indexOf(terms[0], pos)) >= 0) {
        count++; pos += terms[0].length;
        if (count > 30) break;
      }
      score += Math.min(count, 30) * 0.1;

      out.push({ id: doc.id, title: doc.title, score: score, snippet: snippet(doc.text || '', terms) });
    });

    out.sort(function (a, b) { return b.score - a.score; });
    return out.slice(0, 20);
  }

  return { load: load, query: query };
})();
