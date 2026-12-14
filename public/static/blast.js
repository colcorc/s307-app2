// Blast Radius graph (vis-network) + "click an outage, light up its upstream vendors".
(function () {
  var el = document.getElementById('blast-data');
  var box = document.getElementById('blast-graph');
  if (!el || !box) return;
  var G = JSON.parse(el.textContent);
  var AMBER = '#f5a524', RED = '#ef4444', BLUE = '#60a5fa', TEXT = '#e6ecf8', LINE = '#24324f';
  var readout = document.getElementById('outage-readout');
  var baseReadout = readout ? readout.innerHTML : '';

  function style(n) {
    var o = {id: n.id, label: n.label, level: n.level, font: {color: '#0a1020', size: 15, face: 'system-ui, sans-serif'}};
    if (n.kind === 'center') {
      o.shape = 'box'; o.color = {background: AMBER, border: '#ffffff'}; o.borderWidth = 4;
      o.font = {color: '#0a1020', size: 20, bold: true}; o.margin = 12;
    } else if (n.kind === 'vendor') {
      o.shape = 'box'; o.color = {background: AMBER, border: '#b87a0c'}; o.borderWidth = 2; o.margin = 8;
    } else {
      o.shape = 'dot'; o.size = 14; o.label = n.label.replace(/ (?!$)/g, '\n');
      o.color = {background: n.kind === 'org_crit' ? RED : BLUE, border: n.kind === 'org_crit' ? RED : BLUE};
      o.font = {color: TEXT, size: 14, strokeWidth: 3, strokeColor: '#0a1020'};
      o.title = n.label + ' (' + n.sector + ', ' + n.hops + ' hop' + (n.hops > 1 ? 's' : '') + ')';
      if (n.outage) { o.borderWidth = 4; o.color.border = '#ffffff'; o.shadow = {enabled: true, color: '#ffffff', size: 12, x: 0, y: 0}; }
    }
    o._base = JSON.parse(JSON.stringify(o));
    return o;
  }

  if (typeof vis === 'undefined') {
    box.innerHTML = '<p class="muted" style="padding:1rem">The graph library (vis-network) could not load. ' +
      'The table below has the same information.</p>';
    return;
  }

  var nodes = new vis.DataSet(G.nodes.map(style));
  var edges = new vis.DataSet(G.edges.map(function (e, i) {
    var hi = e.crit === 'High';
    return {id: i, from: e.from, to: e.to, label: e.label || '', arrows: 'to',
            color: {color: hi ? '#fb7185' : '#4b5d84', highlight: AMBER},
            width: hi ? 2.2 : 1.2, font: {color: '#9fb0cf', size: 11, strokeWidth: 0, align: 'middle'}};
  }));
  var net = new vis.Network(box, {nodes: nodes, edges: edges}, {
    layout: {hierarchical: {enabled: true, direction: 'UD', sortMethod: 'directed', levelSeparation: 150,
                            nodeSpacing: 150, treeSpacing: 120, shakeTowards: 'roots'}},
    physics: false,
    interaction: {hover: true, tooltipDelay: 100},
    edges: {smooth: {type: 'cubicBezier', forceDirection: 'vertical', roundness: 0.5}}
  });
  // level numbers: upstream are negative; hierarchical layout accepts any integer levels.
  net.once('afterDrawing', function () { net.fit({animation: false}); });

  net.on('click', function (p) {
    if (!p.nodes.length) return;
    var n = nodes.get(p.nodes[0]);
    if (n && n.id.charAt(0) === 'v') {
      var cur = parseInt(G.center.slice(1), 10), vid = parseInt(n.id.slice(1), 10);
      if (vid !== cur) window.location.href = '/blast/vendor/' + vid;
    }
  });

  function reset() {
    nodes.update(nodes.get().map(function (n) {
      var b = style(G.nodes.filter(function (x) { return x.id === n.id; })[0]);
      b.opacity = 1; delete b._base;
      if (!b.shadow) b.shadow = {enabled: false};
      return b;
    }));
  }

  function light(orgId, chip) {
    reset();
    var ups = G.upstream[String(orgId)] || [];
    var ids = {};
    ups.forEach(function (u) { ids['v' + u.vendor_id] = u; });
    var upd = [];
    nodes.get().forEach(function (n) {
      var on = !!ids[n.id] || n.id === 'o' + orgId;
      var u = {id: n.id, opacity: on ? 1 : 0.25};
      if (ids[n.id]) {
        u.color = {background: '#fde68a', border: '#ffffff'}; u.borderWidth = 5;
        u.shadow = {enabled: true, color: '#fde68a', size: 25, x: 0, y: 0};
      }
      upd.push(u);
    });
    nodes.update(upd);
    var names = ups.map(function (u) {
      return '<b>' + u.name + '</b> <span class="muted">(' + (u.hops === 1 ? 'direct' : u.hops + ' hops') + ')</span>';
    });
    var inGraph = Object.keys(ids).filter(function (k) { return nodes.get(k); }).length;
    readout.innerHTML = '<b>' + chip.textContent.trim() + '</b> depends on ' + ups.length + ' vendor' +
      (ups.length === 1 ? '' : 's') + ': ' + (names.join(', ') || 'none recorded') + '. ' +
      inGraph + ' appear in this graph (highlighted).';
  }

  var chips = document.querySelectorAll('#outage-chips [data-org]');
  var active = null;
  chips.forEach(function (c) {
    c.addEventListener('click', function (ev) {
      ev.preventDefault();
      if (active === c) {
        active = null; reset(); readout.innerHTML = baseReadout;
        chips.forEach(function (x) { x.style.outline = ''; });
        return;
      }
      active = c;
      chips.forEach(function (x) { x.style.outline = ''; });
      c.style.outline = '2px solid #fff';
      light(parseInt(c.getAttribute('data-org'), 10), c);
    });
  });
  if (G.selected) {
    chips.forEach(function (c) {
      if (parseInt(c.getAttribute('data-outage'), 10) === G.selected) { active = c; light(parseInt(c.getAttribute('data-org'), 10), c); }
    });
  }
})();
