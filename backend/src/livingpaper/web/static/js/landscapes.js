/* The kit of landscapes. A sheet (a few words, nothing else: see domain/scenery.py) gives a landscape of 2000 x 900.
   The shapes hold no color: they name the inks of a palette (--s1, --mur, --sol: see css/palettes.css), so one drawing prints in
   any palette. The words of the pieces are French and are part of the format of a scenery: renaming one breaks the books that use it.
   No inline style is written: the content security policy of the site refuses it. */
(function (racine) {
  const L = 2000, H = 900, BASE = 690, CX = 1000;
  const v = c => `var(--${c})`;
  const R = (x, y, w, h, f, o = '') => `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${v(f)}" ${o}/>`;
  const C = (x, y, r, f, o = '') => `<circle cx="${x}" cy="${y}" r="${r}" fill="${v(f)}" ${o}/>`;
  const E = (x, y, a, b, f, o = '') => `<ellipse cx="${x}" cy="${y}" rx="${a}" ry="${b}" fill="${v(f)}" ${o}/>`;
  const P = (d, f, o = '') => `<path d="${d}" fill="${v(f)}" ${o}/>`;
  const T = (d, f, w = 3, o = '') => `<path d="${d}" fill="none" stroke="${v(f)}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round" ${o}/>`;
  const G = (x, y, s, t) => `<g transform="translate(${n(x)} ${n(y)}) scale(${n(s)})">${t}</g>`;
  const n = x => Math.round(x * 100) / 100;
  const alea = g => () => { g = (g + 0x6D2B79F5) | 0; let t = Math.imul(g ^ g >>> 15, 1 | g); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
  const suite = (k, f) => Array.from({ length: k }, (_, i) => f(i)).join('');

  /* bands across the whole panorama */
  const vague = (y, a, g, f, pas = 160) => { const r = alea(g); let d = `M-40 ${H + 20}V${y}`; for (let x = -40; x < L + 40; x += pas) d += `q${pas / 4} ${n(-a * (.5 + r()))} ${pas / 2} 0t${pas / 2} 0`; return P(d + `V${H + 20}Z`, f); };
  const houle = (y, a, g, f, pas = 520) => { const r = alea(g); let x = -120 - r() * 200, d = `M${n(x)} ${H + 20}V${y}`, s = 1; while (x < L + 60) { const p = pas * (.7 + r() * .6); d += `q${n(p / 2)} ${n(-s * a * (.7 + r() * .8))} ${n(p)} 0`; x += p; s = -s; } return P(d + `V${H + 20}Z`, f); };

  /* ---------- skies ---------- */
  const bandes = g => R(0, 0, L, H, 's1') + vague(395, 12, g, 's2', 260) + vague(505, 12, g + 1, 's3', 300);
  const nuage = (x, y, s, f) => G(x, y, s, P('M-95 0Q-100-26-70-28Q-62-58-28-52Q-8-82 26-60Q58-70 66-38Q98-36 95 0Z', f));
  const oiseau = (x, y, s, f = 'sol') => T(`M${n(x - 12 * s)} ${n(y - 4 * s)}q${n(6 * s)} ${n(-5 * s)} ${n(12 * s)} ${n(4 * s)}q${n(6 * s)} ${n(-9 * s)} ${n(12 * s)} ${n(-4 * s)}`, f, n(2.6 * s));
  const etoiles = r => `<g class="draw-stars">${suite(70, i => C(n(r() * L), n(250 + r() * 270), i % 5 ? 2 : 3.6, 'a'))}</g>`;
  const CIELS = {
    degage: { nom: 'Dégagé', f: (r, x) => C(x, 410, 50, 'a') },
    lune: { nom: 'Croissant', f: (r, x) => etoiles(r) + P(`M${x + 34} 372A52 52 0 1 1 ${x - 34} 442A46 46 0 0 0 ${x + 34} 372Z`, 'a') },
    nuages: { nom: 'Nuages', f: (r, x) => C(x, 420, 44, 'a') + suite(9, i => nuage(n(100 + i * 225 + r() * 90), n(385 + r() * 110), n(.55 + r() * .6), i % 3 ? 's3' : 'mur')) },
    etoiles: { nom: 'Étoiles', f: r => etoiles(r) + etoiles(r) },
    oiseaux: { nom: 'Oiseaux', f: (r, x) => C(x, 420, 38, 'a') + suite(5, k => { const X = 120 + k * 430 + r() * 120, Y = 375 + r() * 70; return suite(4, i => oiseau(n(X + i * 34 + r() * 14), n(Y + (i % 2 ? 24 : 0) + r() * 16), n(.75 + r() * .5))); }) },
    meteores: { nom: 'Météores', f: r => suite(13, i => { const X = n(60 + i * 155 + r() * 80), Y = n(360 + r() * 150), k = n(.7 + r() * .9); return G(X, Y, k, P('M0 0L92-62 100-48 6 12Z', 's3') + C(0, 4, 9, 'a')); }) },
    pluie: { nom: 'Pluie', f: r => suite(7, i => nuage(n(80 + i * 310 + r() * 80), n(395 + r() * 25), n(1.1 + r() * .5), 'omb')) + suite(80, () => { const x = n(r() * L), y = n(430 + r() * 230); return T(`M${x} ${y}l-9 30`, 's1', 3); }) },
    fumees: { nom: 'Fumées', f: r => suite(6, i => { const x = n(150 + i * 350 + r() * 90), k = n(.8 + r() * .4); return G(x, 650, k, `<g opacity=".85">${P('M-12 0Q-4-70-22-120H34Q20-60 16 0Z', 'omb') + [[4, -120, 28], [-14, -152, 30], [26, -166, 32], [6, -206, 38], [46, -222, 34], [78, -250, 30], [32, -258, 34]].map(([a, b, c]) => C(a, b, c, 'omb')).join('')}</g>`); }) }
  };

  /* ---------- horizons: the distance, then the band that carries the subject ---------- */
  const pente = g => houle(BASE + 4, 20, g + 5, 'mil', 700);
  const terre = g => R(0, 676, L, 60, 'loin') + pente(g);
  const HORIZONS = {
    plaine: { nom: 'Plaine', f: g => houle(640, 12, g, 'loin', 800) + terre(g) },
    collines: { nom: 'Collines', f: g => houle(610, 62, g, 'loin', 420) + terre(g) },
    montagnes: { nom: 'Montagnes', f: (g, r) => suite(9, i => { const x = n(60 + i * 235 + r() * 70), h = n(150 + r() * 130), w = n(150 + r() * 60); return P(`M${x - w} 700L${x} ${700 - h}L${x + w} 700Z`, 'loin') + P(`M${x} ${700 - h}L${n(x - w * .3)} ${n(700 - h * .7)}L${n(x - w * .12)} ${n(700 - h * .76)}L${x} ${n(700 - h * .62)}L${n(x + w * .14)} ${n(700 - h * .76)}L${n(x + w * .3)} ${n(700 - h * .7)}Z`, 'mur') + P(`M${x} ${700 - h}L${n(x + w * .3)} ${n(700 - h * .7)}L${n(x + w * .14)} ${n(700 - h * .76)}L${x} ${n(700 - h * .62)}Z`, 'omb'); }) + terre(g) },
    champs: { nom: 'Champs', f: g => houle(618, 26, g, 'loin', 620) + terre(g) + suite(26, i => T(`M${-60 + i * 84} 790Q${n(260 + i * 57)} 735 ${n(420 + i * 45)} 700`, 'pres', 3, 'opacity=".55"')) },
    foret: { nom: 'Forêt', f: (g, r) => houle(640, 10, g, 'loin') + suite(84, i => { const x = n(i * 24 + r() * 14), h = n(72 + r() * 66); return P(`M${x - 30} 690L${x} ${n(690 - h)}L${x + 30} 690Z`, 'loin'); }) + terre(g) },
    mer: { nom: 'Mer', eau: true, f: (g, r) => R(0, 610, L, 300, 'loin') + suite(30, () => { const x = n(r() * L), y = n(622 + r() * 60); return R(x, y, n(40 + r() * 90), 4, 's3', 'rx="2"'); }) + vague(708, 12, g + 2, 'mil', 130) },
    toits: { nom: 'Toits', f: (g, r) => { let x = -20, t = ''; while (x < L) { const w = n(46 + r() * 50), h = n(60 + r() * 62), c = r() < .5 ? 'loin' : 'mil', k = r(); t += k < .75 ? P(`M${n(x)} 700V${n(690 - h)}L${n(x + w / 2)} ${n(690 - h - 34)}L${n(x + w)} ${n(690 - h)}V700Z`, c) + R(n(x + w * .7), n(690 - h - 34), 9, 30, c) : P(`M${n(x)} 700V${n(690 - h)}H${n(x + w / 2 - 7)}L${n(x + w / 2)} ${n(690 - h - 74)}L${n(x + w / 2 + 7)} ${n(690 - h)}H${n(x + w)}V700Z`, c); if (r() < .7) t += R(n(x + w * .3), n(690 - h + 18), 8, 12, 'lum'); x += w - 2; } return houle(640, 10, g, 'loin') + t.replace(/V700Z/g, 'V740Z').replace(/ 700V/g, ' 740V') + houle(BASE - 6, 7, g + 5, 'mil', 700); } },
    ville: { nom: 'Gratte-ciel', f: (g, r) => { let x = -20, t = ''; while (x < L) { const w = n(44 + r() * 46), h = n(70 + r() * 150); t += R(n(x), n(700 - h), w, h, 'loin') + suite(Math.floor(h / 34), i => r() < .55 ? R(n(x + 10 + r() * (w - 30)), n(700 - h + 14 + i * 32), 9, 12, 's3') : ''); x += w + r() * 10; } return t + terre(g); } },
    dunes: { nom: 'Dunes', f: (g, r) => suite(7, i => { const x = n(i * 330 + r() * 80 - 60), h = n(70 + r() * 60); return P(`M${x - 260} 700Q${x - 60} ${n(690 - h * .7)} ${x} ${n(690 - h)}Q${x + 130} ${n(690 - h * .1)} ${x + 320} 700Z`, 'loin') + P(`M${x} ${n(690 - h)}Q${x + 130} ${n(690 - h * .1)} ${x + 320} 700H${x + 30}Q${x + 60} ${n(690 - h * .4)} ${x} ${n(690 - h)}Z`, 'mil', 'opacity=".5"'); }) + terre(g) },
    falaises: { nom: 'Falaises', f: (g, r) => suite(6, i => { const x = n(i * 370 + r() * 80 - 60), h = n(110 + r() * 80), w = n(210 + r() * 80); return P(`M${x} 700L${x + 16} ${n(690 - h)}Q${x + 80} ${n(680 - h)} ${x + w - 20} ${n(692 - h)}L${x + w - 6} ${n(690 - h * .5)}L${x + w + 22} 700Z`, 'loin') + P(`M${x + w - 74} ${n(690 - h)}L${x + w - 20} ${n(692 - h)}L${x + w - 6} ${n(690 - h * .5)}L${x + w + 22} 700H${x + w - 50}Z`, 'mil') + T(`M${x + 24} ${n(690 - h * .72)}h${w - 110}M${x + 20} ${n(690 - h * .42)}h${w - 96}`, 's2', 4, 'opacity=".5"'); }) + terre(g) }
  };

  /* ---------- small pieces of architecture ---------- */
  const fen = (x, y, w = 13, h = 22, f = 'lum') => R(n(x - w / 2), y, w, h, f);
  const grille = (x0, y0, k, l, dx, dy, w, h, f) => suite(k * l, i => fen(x0 + (i % k) * dx, y0 + Math.floor(i / k) * dy, w, h, f));
  const ogive = (x, b, w, h, f) => P(`M${x - w / 2} ${b}V${n(b - h + w * .6)}Q${x - w / 2} ${n(b - h + w * .1)} ${x} ${b - h}Q${x + w / 2} ${n(b - h + w * .1)} ${x + w / 2} ${n(b - h + w * .6)}V${b}Z`, f);
  const creneaux = (x, y, w, f) => R(x, y, w, 7, f) + suite(Math.floor((w + 6) / 15), i => R(n(x + i * 15), y - 9, 9, 10, f));
  const toitMaison = (x, y, w, h, f = 'toit', d = 8) => P(`M${x - d} ${y}L${x + w * .16} ${y - h}H${x + w * .84}L${x + w + d} ${y}Z`, f);

  /* ---------- companions: on both sides of the subject, feet at 0,0 ---------- */
  const COMPAGNONS = {
    peuplier: { nom: 'Peuplier', f: R(-4, -30, 8, 34, 'sol') + E(0, -108, 25, 92, 'pres') + P('M0-200Q25-190 25-108T0-16Z', 'sol', 'opacity=".45"') },
    rond: { nom: 'Arbre rond', f: R(-5, -48, 10, 52, 'sol') + C(0, -92, 52, 'pres') + P('M8-143A52 52 0 0 1 8-41Q44-92 8-143Z', 'sol', 'opacity=".45"') },
    sapin: { nom: 'Sapin', f: R(-5, -18, 10, 22, 'sol') + P('M0-176L30-112H17L44-60H26L56-12H-56L-26-60H-44L-17-112H-30Z', 'pres') + P('M0-176L30-112H17L44-60H26L56-12H0Z', 'sol', 'opacity=".45"') },
    nu: { nom: 'Arbre nu', f: T('M0 4V-110M0-50L-30-90M0-70L28-112M0-95L-16-138M0-108L10-150M-19-75L-40-78M17-95L40-100', 'sol', 6) },
    palmier: { nom: 'Palmier', f: T('M0 4Q-12-70 10-140', 'sol', 9) + [[-1, 1], [1, 1], [-1, .5], [1, .5]].map(([a, b]) => P(`M10-140Q${10 + a * 40} ${-180 - (1 - b) * 40} ${10 + a * 78} ${-138 - (1 - b) * 60}Q${10 + a * 38} ${-158 - (1 - b) * 30} 10-140Z`, 'pres')).join('') + P('M10-140Q-24-138-34-96Q-6-122 10-140ZM10-140Q42-136 48-94Q26-122 10-140Z', 'pres') },
    maison: { nom: 'Maison', f: R(-46, -62, 92, 66, 'mur') + R(20, -62, 26, 66, 'omb') + R(24, -118, 13, 34, 'omb') + P('M-54-60L-34-104H34L54-60Z', 'toit') + fen(-26, -44, 14, 18) + fen(4, -44, 14, 18) + R(-18, -20, 15, 24, 'sol') },
    tente: { nom: 'Tente', f: P('M-62 4L-6-92H6L62 4Z', 'mur') + P('M6-92L62 4H16L0-92Z', 'omb') + P('M-16 4L0-60 16 4Z', 'sol') + T('M0-92V-118', 'sol', 4) + P('M0-120L30-110 0-100Z', 'toit') },
    lanterne: { nom: 'Lanterne', f: R(-3, -122, 6, 126, 'sol') + R(-11, -6, 22, 10, 'sol') + P('M-12-154H12L8-122H-8Z', 'lum') + P('M-16-154L0-172 16-154Z', 'sol') },
    champignon: { nom: 'Champignon', f: P('M-9 4Q-5-36-8-60H8Q5-36 9 4Z', 'mur') + P('M-48-56Q-44-106 0-108T48-56Q0-44-48-56Z', 'toit') + C(-20, -78, 7, 'mur') + C(8, -90, 8, 'mur') + C(28, -68, 5, 'mur') },
    rocher: { nom: 'Rocher', eau: true, f: P('M-62 6L-44-42-10-66 26-52 48-22 66 6Z', 'pres') + P('M-10-66L26-52 48-22 66 6H14L22-28Z', 'sol', 'opacity=".5"') },
    meule: { nom: 'Meule', f: P('M-44 4Q-52-52 0-76Q52-52 44 4Z', 'ble') + P('M10-70Q50-46 44 4H16Q26-36 10-70Z', 'toit', 'opacity=".45"') },
    voilier: { nom: 'Voilier', eau: true, seulEau: true, f: P('M-44-14H46L32 8H-32Z', 'sol') + T('M2-14V-122', 'sol', 4) + P('M-4-24V-116L-42-24Z', 'mur') + P('M8-24V-104L42-24Z', 'omb') },
    immeuble: { nom: 'Immeuble', depuis: 1914, f: R(-34, -170, 68, 174, 'mur') + R(12, -170, 22, 174, 'omb') + grille(-20, -154, 3, 5, 18, 30, 9, 16, 'pres') }
  };

  /* ---------- subjects: a single one, in the middle, feet at 0,0 ---------- */
  const mat = (x, h, w) => R(x - 3, -h, 6, h, 'sol') + [.93, .62, .34].map((k, i) => P(`M${n(x - w * (.6 + i * .2))} ${n(-h * k)}H${n(x + w * (.6 + i * .2))}Q${n(x + w * (.5 + i * .2))} ${n(-h * k + h * .13)} ${n(x + w * (.62 + i * .2))} ${n(-h * k + h * .24)}H${n(x - w * (.62 + i * .2))}Q${n(x - w * (.5 + i * .2))} ${n(-h * k + h * .13)} ${n(x - w * (.6 + i * .2))} ${n(-h * k)}Z`, 'mur') + P(`M${n(x + w * .15)} ${n(-h * k)}H${n(x + w * (.6 + i * .2))}Q${n(x + w * (.5 + i * .2))} ${n(-h * k + h * .13)} ${n(x + w * (.62 + i * .2))} ${n(-h * k + h * .24)}H${n(x + w * .15)}Z`, 'omb')).join('');
  const champi = (x, y, s, f) => G(x, y, s, P('M-15 6Q-8-60-13-104H13Q8-60 15 6Z', 'mur') + P('M4-104H13Q8-60 15 6H4Z', 'omb') + P('M-80-94Q-72-172 0-174T80-94Q0-74-80-94Z', f) + E(0, -93, 60, 8, 'omb') + C(-36, -122, 10, 'mur') + C(2, -148, 12, 'mur') + C(40, -120, 9, 'mur'));
  const SUJETS = {
    aucun: { nom: 'Aucun', vide: true, f: '' },
    demeure: { nom: 'Demeure à balcon', f: R(-150, -168, 300, 172, 'mur') + R(86, -168, 64, 172, 'omb') + P('M-162-168L-138-232H138L162-168Z', 'toit') + R(-162, -174, 324, 9, 'omb') + R(-112, -262, 20, 44, 'omb') + R(94, -262, 20, 44, 'omb') +
      [-90, 0, 90].map(x => P(`M${x - 17}-178V-206Q${x}-224 ${x + 17}-206V-178Z`, 'mur') + fen(x, -204, 15, 24)).join('') + [-116, -62, 62, 116].map(x => fen(x, -146, 20, 40) + fen(x, -66, 20, 40)).join('') +
      ogive(0, -78, 40, 74, 'lum') + R(-1.5, -146, 3, 66, 'mur') + R(-46, -82, 92, 7, 'sol') + R(-46, -104, 92, 5, 'sol') + suite(9, i => R(-45 + i * 11, -102, 3, 22, 'sol')) + ogive(0, 4, 36, 66, 'sol') },
    chateau: { nom: 'Château fort', f: R(-120, -140, 240, 144, 'mur') + R(30, -140, 90, 144, 'omb') + creneaux(-120, -144, 240, 'mur') + R(-40, -210, 74, 100, 'mur') + R(8, -210, 26, 100, 'omb') + creneaux(-44, -212, 84, 'mur') +
      [[-150, 52, 214], [98, 52, 214]].map(([x, w, h]) => R(x, -h, w, h + 4, 'mur') + R(x + w * .62, -h, w * .38, h + 4, 'omb') + P(`M${x - 8} ${-h}L${x + w / 2} ${-h - 86}L${x + w + 8} ${-h}Z`, 'toit') + fen(x + 22, -h + 30, 9, 24) + fen(x + 22, -h + 98, 9, 24)).join('') + P('M-5-210V-262H-1V-258L34-246-1-234V-210Z', 'toit') + fen(-14, -186, 9, 22) + fen(18, -186, 9, 22) + [-74, 74].map(x => fen(x, -98, 9, 24)).join('') + ogive(0, 4, 50, 76, 'sol') },
    manoir: { nom: 'Manoir', f: R(-160, -128, 320, 132, 'mur') + R(100, -128, 60, 132, 'omb') + P('M-168-126L-146-176H146L168-126Z', 'toit') + [[-96, 1], [96, 1]].map(([x]) => P(`M${x - 44} 4V-150L${x}-222L${x + 44}-150V4Z`, 'mur') + P(`M${x} -222L${x + 44}-150V4H${x + 20}V-190Z`, 'omb') + T(`M${x - 50}-142L${x}-226L${x + 50}-142`, 'toit', 11) + fen(x, -176, 14, 26) + fen(x - 17, -112, 14, 30) + fen(x + 13, -112, 14, 30) + fen(x - 17, -50, 14, 30) + fen(x + 13, -50, 14, 30)).join('') +
      [-30, 20].map(x => R(x, -222, 16, 56, 'omb') + R(x - 3, -226, 22, 7, 'toit')).join('') + grille(-26, -108, 3, 1, 26, 0, 14, 30) + ogive(0, 4, 34, 54, 'sol') },
    clocher: { nom: 'Clocher de village', f: R(-20, -92, 172, 96, 'mur') + R(96, -92, 56, 96, 'omb') + P('M-20-90L0-148H138L164-90Z', 'toit') + [28, 72, 116].map(x => ogive(x, -24, 16, 46, 'lum')).join('') + R(-84, -192, 72, 196, 'mur') + R(-38, -192, 26, 196, 'omb') + P('M-92-190L-48-322-4-190Z', 'toit') + P('M-48-322L-4-190H-34Z', 'sol', 'opacity=".3"') + T('M-48-322V-352M-58-340H-38', 'sol', 4) + ogive(-60, -140, 16, 38, 'sol') + ogive(-34, -140, 13, 38, 'sol') + C(-52, -112, 11, 'lum') + ogive(-52, 4, 28, 56, 'sol') +
      G(-172, 6, .92, COMPAGNONS.maison.f) + G(208, 6, .8, COMPAGNONS.maison.f) },
    moulin: { nom: 'Moulin', f: P('M-46 4L-32-150H32L46 4Z', 'mur') + P('M6-150H32L46 4H14Z', 'omb') + P('M-39-148Q0-218 39-148Z', 'toit') + ogive(0, 4, 26, 46, 'sol') + fen(0, -96, 15, 22) + `<g transform="translate(0 -160) rotate(24)">` + [0, 90, 180, 270].map(a => `<g transform="rotate(${a})">${R(-3, -132, 6, 132, 'sol')}${R(3, -130, 28, 96, 's3')}${T('M3-106H31M3-82H31M3-58H31M17-130V-34', 'sol', 2)}</g>`).join('') + C(0, 0, 8, 'sol') + '</g>' },
    ferme: { nom: 'Ferme', f: R(-150, -84, 200, 88, 'mur') + P('M-162-82L-132-150H34L62-82Z', 'toit') + R(-120, -166, 16, 40, 'omb') + grille(-124, -60, 2, 1, 38, 0, 18, 24) + grille(-6, -60, 2, 1, 32, 0, 18, 24) + ogive(-46, 4, 26, 52, 'sol') + P('M50 4V-104L104-164 158-104V4Z', 'toit') + P('M104-164L158-104V4H124V-142Z', 'sol', 'opacity=".3"') + R(80, -66, 48, 70, 'sol') + T('M80-66L128 4M128-66L80 4', 'mur', 3) + R(94, -122, 20, 22, 'sol') },
    phare: { nom: 'Phare', eau: true, f: P('M-120 14Q-90-40-34-46H40Q96-34 124 14Z', 'pres') + P('M-30-44L-20-250H20L30-44Z', 'mur') + P('M4-250H20L30-44H8Z', 'omb') + P('M-28-86L-26-128H26L28-86ZM-23.500-178L-21.500-218H21.500L23.500-178Z', 'toit') + R(-30, -258, 60, 9, 'sol') + R(-15, -290, 30, 33, 'lum') + P('M-21-289Q0-326 21-289Z', 'toit') + ogive(0, -44, 18, 34, 'sol') },
    navire: { nom: 'Navire', eau: true, seulEau: true, f: T('M136-52L214-104', 'sol', 6) + mat(-84, 220, 44) + mat(6, 276, 56) + mat(92, 226, 44) + P('M118-44L206-98 118-154Z', 's3') + P('M-164-62L-150-30Q0-14 158-58L134 14H-128Z', 'sol') + T('M-140-14Q0 0 142-28', 'toit', 6) + P('M6-276L44-286 6-298Z', 'toit') },
    tour: { nom: 'Tour isolée', f: P('M-42 4L-34-250H34L42 4Z', 'mur') + P('M8-250H34L42 4H12Z', 'omb') + R(-44, -262, 88, 16, 'omb') + P('M-50-260L0-352 50-260Z', 'toit') + P('M0-352L50-260H16Z', 'sol', 'opacity=".3"') + fen(-6, -222, 13, 28) + fen(4, -150, 11, 24, 'sol') + fen(-10, -88, 11, 24, 'sol') + ogive(0, 4, 28, 46, 'sol') + T('M-42 0Q-54-40-38-70T-34-130', 'pres', 7) },
    usine: { nom: 'Usine', depuis: 1800, f: [[-120, 262], [-72, 226], [122, 288]].map(([x, h]) => P(`M${x - 15} 0L${x - 10}-${h}H${x + 10}L${x + 15} 0Z`, 'toit') + R(x - 13, -h - 4, 26, 10, 'sol') + P(`M${x - 6}-${h + 8}q-22-24 2-42t20-34q34 10 18 36t-20 40Z`, 's3')).join('') + R(-170, -104, 340, 108, 'mur') + suite(5, i => P(`M${-170 + i * 68}-102V-156L${-102 + i * 68}-102Z`, 'toit') + P(`M${-162 + i * 68}-108V-138L${-124 + i * 68}-108Z`, 'lum')) + suite(8, i => fen(-146 + i * 42, -78, 20, 34)) + R(-20, -34, 40, 38, 'sol') },
    immeubles: { nom: 'Immeubles', depuis: 1914, f: [[-164, 70, 170], [-92, 64, 250], [-26, 76, 330], [52, 60, 214], [114, 62, 150]].map(([x, w, h], i) => R(x, -h, w, h + 4, i % 2 ? 'omb' : 'mur') + grille(x + 14, -h + 16, 3, Math.floor((h - 30) / 28), (w - 28) / 2, 28, 10, 15, i % 2 ? 'pres' : 'lum')).join('') + R(9, -362, 6, 34, 'sol') },
    ruines: { nom: 'Ruines', f: P('M-176 4V-96L-160-112-150-104V-150L-120-186-98-176-90-214-60-236-40-220V-120H20V-190L38-216 60-196 72-150 100-140 104-92 150-84 172-40V4Z', 'mur') + P('M38-216L60-196 72-150 100-140 104-92 150-84 172-40V4H122V-60L60-84V-160Z', 'omb') + ogive(-120, 4, 42, 100, 'sol') + ogive(-60, 4, 42, 130, 'sol') + ogive(4, 4, 46, 100, 'sol') + ogive(70, 4, 38, 78, 'sol') + ogive(-64, -146, 20, 48, 's3') + P('M-206 6l10-22 24-4 14 26ZM186 6l8-26 26 6 10 20Z', 'omb') },
    temple: { nom: 'Portique', f: R(-170, -14, 340, 18, 'omb') + R(-154, -30, 308, 18, 'mur') + R(-132, -156, 264, 126, 'sol') + suite(6, i => R(-140 + i * 51, -156, 25, 126, 'mur') + R(-124 + i * 51, -156, 9, 126, 'omb')) + R(-154, -182, 308, 28, 'mur') + P('M-166-180L0-256 166-180Z', 'toit') + P('M-112-190L0-240 112-190Z', 'mur') + C(0, -206, 10, 'lum') },
    coupoles: { nom: 'Coupoles', f: R(-130, -110, 260, 114, 'mur') + R(70, -110, 60, 114, 'omb') + R(-62, -144, 124, 36, 'mur') + P('M-74-142Q-88-214 0-256Q88-214 74-142Z', 'toit') + P('M0-256Q88-214 74-142H34Q54-210 0-256Z', 'sol', 'opacity=".3"') + T('M0-256V-282', 'sol', 4) + [-100, 100].map(x => P(`M${x - 28}-108Q${x - 34}-142 ${x}-160Q${x + 34}-142 ${x + 28}-108Z`, 'toit')).join('') + [-170, 170].map(x => R(x - 11, -240, 22, 244, 'mur') + R(x + 2, -240, 9, 244, 'omb') + R(x - 17, -190, 34, 8, 'toit') + P(`M${x - 14}-240Q${x}-262 ${x}-288Q${x}-262 ${x + 14}-240Z`, 'toit')).join('') + [-88, -46, 46, 88].map(x => ogive(x, -30, 20, 52, 'lum')).join('') + ogive(0, 4, 46, 88, 'sol') },
    pagode: { nom: 'Pagode', f: suite(4, i => { const w = 104 - i * 20, y = -i * 66; return R(-w * .72, y - 48, w * 1.44, 52, 'mur') + R(w * .34, y - 48, w * .38, 52, 'omb') + [-.42, 0, .42].map(k => fen(n(k * w), y - 38, 14, 28, i ? 'lum' : 'sol')).join('') + P(`M${-w * 1.32}-${-y + 54}Q${-w * .9}-${-y + 50} ${-w * .6}-${-y + 76}H${w * .6}Q${w * .9}-${-y + 50} ${w * 1.32}-${-y + 54}Q${w}-${-y + 38} ${w * .7}-${-y + 40}H${-w * .7}Q${-w}-${-y + 38} ${-w * 1.32}-${-y + 54}Z`, 'toit'); }) + T('M0-274V-330M-9-300H9M-6-314H6', 'sol', 5) },
    arbre: { nom: 'Grand arbre', f: P('M-26 6Q-10-80-24-150H26Q12-80 34 6Z', 'sol') + T('M0-120Q50-150 84-180M-4-130Q-50-150-82-176', 'sol', 13) + [[-92, -198, 62], [-34, -250, 78], [44, -252, 74], [102, -196, 60], [0, -196, 72]].map(([x, y, r]) => C(x, y, r, 'pres')).join('') + [[-98, -216, 40], [-36, -276, 50], [40, -280, 42]].map(([x, y, r]) => C(x, y, r, 'mil')).join('') },
    champignon: { nom: 'Champignons géants', f: champi(96, 0, 1.05, 'lum') + champi(-112, 4, .86, 'lum') + champi(-14, 6, 1.72, 'toit') + champi(172, 8, .55, 'toit') + champi(-186, 8, .48, 'toit') },
    pont: { nom: 'Pont de pierre', eau: true, f: P('M-330 10V-96Q0-190 330-96V10H282V-34Q250-94 200-94T118-34V10H88V-54Q50-128 0-128T-88-54V10H-118V-34Q-150-94-200-94T-282-34V10Z', 'mur') + P('M-330-96Q0-190 330-96V-80Q0-174-330-80Z', 'omb') + [[-300, -86], [300, -86], [-103, -120], [103, -120]].map(([x, y]) => R(x - 9, y - 26, 18, 30, 'toit')).join('') },
    train: { nom: 'Train', depuis: 1830, f: P('M-420 10L-396-22H396L420 10Z', 'pres') + R(-400, -26, 800, 5, 'sol') + [-330, -196].map(x => R(x, -108, 122, 74, 'toit') + R(x - 5, -116, 132, 10, 'sol') + grille(x + 22, -94, 4, 1, 26, 0, 16, 26) + C(x + 26, -34, 12, 'sol') + C(x + 96, -34, 12, 'sol')).join('') + R(-60, -134, 74, 98, 'toit') + R(-70, -144, 94, 11, 'sol') + R(-44, -120, 40, 34, 'lum') + R(14, -98, 142, 58, 'mur') + R(14, -58, 142, 18, 'omb') + P('M116-98L108-146H146L138-98Z', 'sol') + R(60, -114, 26, 18, 'toit') + P('M156-40L196-22H150Z', 'sol') + C(-22, -44, 21, 'sol') + C(46, -40, 17, 'sol') + C(92, -40, 17, 'sol') + C(138, -40, 17, 'sol') + P('M120-154Q86-190 40-184Q10-226-50-208Q-104-238-160-206Q-90-196-60-180Q0-166 40-162Q90-150 120-154Z', 's3') },
    ballon: { nom: 'Ballon', eau: true, depuis: 1783, f: P('M0-150Q-96-216-92-290Q-84-372 0-374T92-290Q96-216 0-150Z', 'mur') + P('M0-150Q-46-216-44-290Q-40-372 0-374T44-290Q46-216 0-150Z', 'toit') + P('M0-150Q96-216 92-290Q84-372 0-374Q66-360 66-290Q64-216 0-150Z', 'omb') + T('M-26-168L-15-112M26-168L15-112M0-152V-112', 'sol', 3) + P('M-20-114H20L15-82H-15Z', 'sol') }
  };

  /* ---------- foregrounds: always end in the ink of the ground, which carries the text ---------- */
  const sol = (g, y = 838) => houle(y, 10, g + 9, 'sol', 420);
  const PREMIERS = {
    simple: { nom: 'Sol nu', f: g => sol(g, 826) },
    herbes: { nom: 'Herbes', f: (g, r) => suite(180, i => { const x = n(i * 11.2 + r() * 8), h = n(26 + r() * 46), p = n(-14 + r() * 28); return P(`M${x - 5} 850Q${x} ${850 - h * .6} ${n(x + p)} ${n(836 - h)}Q${n(x + 5)} ${n(850 - h * .5)} ${x + 6} 850Z`, 'sol'); }) + sol(g) },
    bles: { nom: 'Blés', terre: true, f: (g, r) => suite(130, i => { const x = n(i * 15.5 + r() * 8), h = n(58 + r() * 34), p = n(4 + r() * 14); return T(`M${x} 850Q${x} ${n(850 - h * .6)} ${n(x + p)} ${n(850 - h)}`, 'sol', 3) + `<ellipse cx="${n(x + p + 2)}" cy="${n(842 - h)}" rx="5" ry="14" fill="var(--ble)" transform="rotate(16 ${n(x + p + 2)} ${n(842 - h)})"/>`; }) + sol(g) },
    roseaux: { nom: 'Roseaux', f: (g, r) => suite(62, i => { const x = n(i * 33 + r() * 22), h = n(70 + r() * 66), p = n(-8 + r() * 16); return T(`M${x} 850L${n(x + p)} ${n(850 - h)}`, 'sol', 3.5) + (i % 2 ? `<rect x="${n(x + p - 5)}" y="${n(842 - h)}" width="10" height="30" rx="5" fill="var(--toit)"/>` : P(`M${x} 850Q${x + 8} ${n(850 - h * .5)} ${n(x + 26)} ${n(850 - h * .8)}Q${x + 16} ${n(850 - h * .4)} ${x + 6} 850Z`, 'sol')); }) + sol(g) },
    haie: { nom: 'Haie', terre: true, f: (g, r) => suite(46, i => C(n(i * 45 + r() * 14), n(838 + r() * 10), n(28 + r() * 16), 'sol')) + sol(g) },
    fleurs: { nom: 'Fleurs', terre: true, f: (g, r) => suite(64, i => { const x = n(i * 32 + r() * 18), h = n(34 + r() * 50), c = ['toit', 'mur', 'a'][i % 3]; return T(`M${x} 850V${n(850 - h)}M${x} ${n(850 - h * .4)}q10-4 14-16`, 'sol', 3) + [0, 72, 144, 216, 288].map(a => `<circle cx="${n(x + 7.5 * Math.cos(a * Math.PI / 180))}" cy="${n(850 - h + 7.5 * Math.sin(a * Math.PI / 180))}" r="6" fill="var(--${c})"/>`).join('') + C(x, n(850 - h), 4.5, 'sol'); }) + sol(g) },
    vagues: { nom: 'Vagues', seulEau: true, f: g => vague(758, 18, g + 1, 'pres', 150) + vague(812, 22, g + 3, 'sol', 190) },
    balustrade: { nom: 'Balustrade', f: g => R(0, 846, L, 60, 'sol') + R(0, 780, L, 13, 'mur') + R(0, 793, L, 4, 'omb') + suite(58, i => { const x = i * 35 + 8; return i % 8 === 0 ? '' : P(`M${x - 6} 797H${x + 6}L${x + 4} 805Q${x + 13} 822 ${x + 5} 838V846H${x - 5}V838Q${x - 13} 822 ${x - 4} 805Z`, 'mur'); }) + suite(8, i => R(i * 280 - 7, 772, 30, 76, 'mur') + R(i * 280 + 13, 772, 10, 76, 'omb') + R(i * 280 - 12, 764, 40, 10, 'mur')) + R(0, 842, L, 10, 'mur') + R(0, 850, L, 5, 'omb') },
    barriere: { nom: 'Barrière', terre: true, f: (g, r) => R(0, 790, L, 9, 'sol') + R(0, 818, L, 9, 'sol') + suite(24, i => P(`M${i * 86 + 4} 850V774l7-9 7 9V850Z`, 'sol')) + suite(90, i => { const x = n(i * 22.4 + r() * 12), h = n(12 + r() * 18); return P(`M${x - 5} 850L${x + 3} ${n(838 - h)}L${x + 7} 850Z`, 'sol'); }) + sol(g) },
    rochers: { nom: 'Rochers', f: (g, r) => suite(16, i => { const x = n(i * 132 + r() * 50), h = n(34 + r() * 62), w = n(56 + r() * 40); return P(`M${x - w} 856L${n(x - w * .6)} ${n(850 - h * .7)}L${x} ${n(850 - h)}L${n(x + w * .7)} ${n(850 - h * .5)}L${x + w} 856Z`, 'sol') + P(`M${n(x - w * .6)} ${n(850 - h * .7)}L${x} ${n(850 - h)}L${n(x - w * .1)} ${n(850 - h * .62)}Z`, 'mil'); }) + sol(g, 846) },
    neige: { nom: 'Neige', terre: true, f: (g, r) => houle(752, 22, g + 4, 'omb', 480) + houle(780, 20, g + 6, 'mur', 560) + sol(g, 846) }
  };

  /* ---------- indoors: a wall with windows, a wooden floor, and indoor subjects ---------- */
  const mur = () => { let d = `M0 0H${L}V730H0Z`; for (let i = 0; i < 10; i++) if (i !== 4 && i !== 5) { const x = 100 + i * 200; d += `M${x - 46} 640V420Q${x - 46} 366 ${x} 366T${x + 46} 420V640Z`; } return `<path fill-rule="evenodd" d="${d}" fill="${v('loin')}"/>` + suite(10, i => { if (i === 4 || i === 5) return ''; const x = 100 + i * 200; return T(`M${x} 368V640M${x - 46} 470H${x + 46}M${x - 46} 560H${x + 46}`, 'mur', 5) + P(`M${x - 62} 344H${x - 26}Q${x - 30} 520 ${x - 66} 690H${x - 82}Q${x - 58} 520 ${x - 62} 344ZM${x + 62} 344H${x + 26}Q${x + 30} 520 ${x + 66} 690H${x + 82}Q${x + 58} 520 ${x + 62} 344Z`, 'toit') + R(x - 84, 336, 168, 9, 'sol'); }) + R(0, 316, L, 8, 'mil') + R(0, 664, L, 40, 'mil') + R(0, 700, L, 200, 'pres') + suite(26, i => T(`M${n(1000 + (i - 13) * 84)} 704L${n(1000 + (i - 13) * 150)} 900`, 'sol', 2.5, 'opacity=".45"')); };
  HORIZONS.interieur = { nom: 'Intérieur', dedans: true, f: () => mur() };
  Object.assign(SUJETS, {
    cheminee: { nom: 'Cheminée', dedans: true, f: R(-118, -150, 236, 164, 'mur') + R(80, -150, 38, 164, 'omb') + R(-136, -168, 272, 20, 'sol') + P('M-66 14V-78Q-66-112 0-112T66-78V14Z', 'sol') + P('M-34 12Q-50-28-18-60Q-14-38 2-34Q2-66 22-84Q20-52 36-34T30 12Z', 'toit') + P('M-14 12Q-22-14-2-32Q12-20 14 12Z', 'lum') + R(-60, -332, 120, 142, 'sol') + R(-50, -322, 100, 122, 's3') + P('M-50-200V-240Q-20-268 0-244T50-256V-200Z', 'mil') + R(-108, -196, 14, 28, 'toit') + P('M94-168V-196H110V-168Z', 'lum') },
    bureau: { nom: 'Bureau et livres', dedans: true, f: R(-150, -330, 300, 340, 'sol') + suite(4, k => suite(17, i => { const h = 44 + ((i * 7 + k * 5) % 5) * 5; return R(-140 + i * 16.6, -262 + k * 78 - h, 13, h, ['toit', 'mur', 'lum', 'omb', 'mil'][(i * 3 + k) % 5]); })) + R(-190, -78, 380, 14, 'mur') + R(-176, -66, 22, 80, 'omb') + R(154, -66, 22, 80, 'omb') + P('M96-78V-112H88L104-138H128L140-112H112V-78Z', 'lum') + R(-90, -90, 70, 12, 'toit') + R(-82, -101, 60, 11, 'mur') },
    lit: { nom: 'Lit', dedans: true, f: R(-180, -178, 16, 192, 'sol') + R(164, -118, 16, 132, 'sol') + R(-166, -148, 22, 120, 'toit') + R(-166, -52, 332, 46, 'mur') + P('M-160-52Q-156-92-116-92T-70-52Z', 'mur') + P('M-84-56Q0-86 166-66V-6H-84Z', 'toit') + P('M40-74Q110-78 166-66V-6H40Z', 'sol', 'opacity=".25"') },
    table: { nom: 'Table dressée', dedans: true, f: R(-3, -344, 6, 60, 'sol') + P('M-70-262Q-60-286 0-288T70-262Z', 'sol') + [-52, 0, 52].map(x => P(`M${x - 6}-262Q${x}-282 ${x + 6}-262Z`, 'lum') + C(x, -258, 9, 'lum')).join('') + P('M-190-86H190L214 6H-214Z', 'mur') + P('M-214 6H214V16Q180 28 150 16T90 16 30 16-30 16-90 16-150 16-214 16Z', 'omb') + [-120, -20, 90].map(x => E(x, -62, 26, 7, 's3')).join('') + P('M40-78V-122H54V-78Z', 'toit') + P('M-76-74Q-80-108-58-110T-38-74Z', 'lum') }
  });
  PREMIERS.parquet = { nom: 'Parquet nu', dedans: true, f: g => sol(g, 852) };

  /* ---------- inks: 16 palettes of twelve colors ---------- */
  const NOMS_ENCRES = ['s1', 's2', 's3', 'a', 'loin', 'mil', 'pres', 'sol', 'mur', 'omb', 'toit', 'lum'];
  const PALETTES = {
    corail: { nom: 'Corail', c: '#F4866F #F8A78C #FCCAB4 #FFF3D0 #D0708A #9A4A78 #672F60 #3A1D44 #FFEDE4 #EBB4AC #D23B3F #FFD25E' },
    brique: { nom: 'Brique', c: '#E5573C #EE7C57 #F6A57E #FFE9A8 #B93C3A #8E2B35 #66202E #3F1523 #FFEADB #F0B79A #1F5560 #FFD25E' },
    safran: { nom: 'Safran', c: '#F9B21F #FBC648 #FDDC83 #FFFFFF #E98932 #C9572C #933425 #561D1D #FFF8E6 #F3CE95 #17606A #17606A' },
    citron: { nom: 'Citron', c: '#FFDB2E #FFE561 #FFF09B #F2603C #A5C548 #5B9C56 #2C6E50 #154639 #FFFFFF #DDE5B9 #E4483B #174A40' },
    tilleul: { nom: 'Tilleul', c: '#BFD45C #D2E082 #E6EEB2 #FFFFFF #95AB42 #687F33 #475C2A #2A3B1F #FFFFFF #DAE2B9 #B8432C #F6C23F' },
    prairie: { nom: 'Prairie', c: '#7CC8E0 #A5DAE6 #D3EEEA #FFD63F #8CC065 #569848 #2F6F3D #14412C #FFFFFF #D6E3CB #DB463A #2B5F7A' },
    celadon: { nom: 'Céladon', c: '#72C6AE #9BD7C0 #C8EAD7 #FFF3B0 #57A395 #2A7C75 #185A5A #0D3A41 #FFFFFF #C5DFD9 #E55F3B #F8C64B' },
    lagune: { nom: 'Lagune', nuit: 1, c: '#0F7886 #22929A #4CAFAC #FFE08A #0E6474 #0B5063 #093D50 #062838 #E6F6EF #A2D2CB #F4785A #FFD25E' },
    givre: { nom: 'Givre', c: '#B4DBEC #CFE8F2 #E9F5FA #F26B4E #96C0D8 #689BBD #396F94 #1A4060 #FFFFFF #C2DAE8 #C9413A #F7B93E' },
    cobalt: { nom: 'Cobalt', c: '#3B78DA #689BE7 #A2C4F3 #FFE37A #2E5DBD #21479A #193377 #111F4B #FFFFFF #C0D3F3 #F0633E #FFD25E' },
    nuit: { nom: 'Nuit', nuit: 1, c: '#14245A #1F3677 #2F4F98 #FFF0B8 #1A2D69 #13225A #0E1A48 #0A1233 #93A9E2 #6C83C6 #D0566E #FFD25E' },
    ardoise: { nom: 'Ardoise', c: '#96ADC0 #B5C6D3 #D6E0E7 #FFFFFF #778FA5 #526B85 #384E65 #203144 #FAFBFC #C5D1DB #8F3636 #F2B544' },
    mauve: { nom: 'Mauve', c: '#B39BE2 #CAB7EC #E3D7F6 #FFE37A #8D75C8 #6750A7 #473781 #2B2156 #FFFFFF #D5C8EE #E0507A #F8C64B' },
    prune: { nom: 'Prune', nuit: 1, c: '#4A2A6B #653B82 #89539C #FFD9A0 #3F2560 #341D52 #291642 #1C0F30 #C9A2D8 #9B6FB2 #E8637A #FFD25E' },
    rose: { nom: 'Rose', c: '#F38FB1 #F7AEC6 #FBD0DC #FFFFFF #DA6793 #A93D72 #792756 #4A153A #FFF6F6 #F2BDCB #256A70 #F7C548' },
    braise: { nom: 'Braise', nuit: 1, c: '#5E1231 #911D39 #CC3C3C #FFA04E #741532 #54102B #3B0B23 #250718 #EE9A80 #BB5F59 #30091F #FFC24B' }
  };
  /* wheat stays golden, even when the ink of the windows is dark */
  const BLE = { safran: '#FFE48A', citron: '#FFDB2E', prairie: '#FFD63F' };
  const encres = id => { const p = PALETTES[id], c = p.c.split(' '); return NOMS_ENCRES.map((k, i) => `--${k}:${c[i]}`).join(';') + `;--ble:${BLE[id] || couleur(id, 'lum')};--nuit:${p.nuit ? 1 : 0};--fig:${c[7]}`; };
  const couleur = (id, k) => PALETTES[id].c.split(' ')[NOMS_ENCRES.indexOf(k)];

  /* ---------- the sheet, its rules, its fallback ---------- */
  const SECOURS = { epoque: 0, ciel: 'degage', horizon: 'collines', sujet: 'aucun', compagnons: [], premierPlan: 'simple', palettes: Object.keys(PALETTES).slice(0, 10), graine: 3 };
  /* pieces that look the same far away and close by */
  const JUMEAUX = { foret: ['sapin'], ville: ['immeuble', 'immeubles'], toits: ['maison'], montagnes: [], falaises: ['rocher'] };
  const CHAUD = ['palmier', 'dunes'], FROID = ['neige', 'sapin'], CULTURE = ['champs', 'bles', 'meule', 'fleurs', 'champignon', 'haie'];

  /** Reads a sheet again. Gives one that can always be drawn, and the list of what was changed. */
  function corrige(brute) {
    const f = { ...SECOURS, ...brute, compagnons: [...(brute.compagnons || [])] }, notes = [];
    const change = (k, val, regle) => { notes.push({ regle, champ: k, avant: f[k], apres: val }); f[k] = val; };
    const ote = (test, regle) => { const g = f.compagnons.filter(c => !test(c)); if (g.length < f.compagnons.length) { notes.push({ regle, champ: 'compagnons', avant: f.compagnons, apres: g }); f.compagnons = g; } };
    if (!CIELS[f.ciel]) change('ciel', SECOURS.ciel, 'inconnu');
    if (!HORIZONS[f.horizon]) change('horizon', SECOURS.horizon, 'inconnu');
    if (!SUJETS[f.sujet]) change('sujet', 'aucun', 'inconnu');
    if (!PREMIERS[f.premierPlan]) change('premierPlan', 'simple', 'inconnu');
    ote(c => !COMPAGNONS[c], 'inconnu');
    f.compagnons = f.compagnons.slice(0, 2);
    const eau = !!HORIZONS[f.horizon].eau;
    /* 1. what stands on what */
    if (SUJETS[f.sujet].seulEau && !eau) change('horizon', 'mer', 'appui');
    const mer = !!HORIZONS[f.horizon].eau;
    ote(c => mer ? !COMPAGNONS[c].eau : COMPAGNONS[c].seulEau, 'appui');
    if (PREMIERS[f.premierPlan].seulEau && !mer) change('premierPlan', 'herbes', 'appui');
    if (PREMIERS[f.premierPlan].terre && mer) change('premierPlan', 'vagues', 'appui');
    if (f.sujet === 'train' && mer) change('sujet', 'navire', 'appui');
    const dedans = !!HORIZONS[f.horizon].dedans || !!SUJETS[f.sujet].dedans;
    if (dedans) {
      if (!HORIZONS[f.horizon].dedans) change('horizon', 'interieur', 'dedans');
      if (!SUJETS[f.sujet].dedans && f.sujet !== 'aucun') change('sujet', 'aucun', 'dedans');
      ote(() => true, 'dedans'); if (f.premierPlan !== 'parquet') change('premierPlan', 'parquet', 'dedans');
    } else if (f.premierPlan === 'parquet') change('premierPlan', 'simple', 'dedans');
    /* 2. time: no piece more recent than the story */
    if (f.epoque) {
      if ((SUJETS[f.sujet].depuis || 0) > f.epoque) change('sujet', 'aucun', 'époque');
      if (f.horizon === 'ville' && f.epoque < 1914) change('horizon', 'toits', 'époque');
      ote(c => (COMPAGNONS[c].depuis || 0) > f.epoque, 'époque');
    }
    /* 3. kind: the pieces of tales stay in tales */
    if (f.imaginaire === false) {
      if (f.sujet === 'champignon') change('sujet', 'arbre', 'registre');
      if (f.ciel === 'meteores') change('ciel', 'nuages', 'registre');
      ote(c => c === 'champignon', 'registre');
    }
    /* 4. climate */
    const chaud = CHAUD.includes(f.horizon) || f.compagnons.some(c => CHAUD.includes(c));
    if (chaud) { ote(c => FROID.includes(c), 'climat'); if (f.premierPlan === 'neige') change('premierPlan', 'simple', 'climat'); }
    if (f.horizon === 'dunes') { ote(c => !['palmier', 'tente', 'rocher'].includes(c), 'climat'); if (CULTURE.includes(f.premierPlan) || f.premierPlan === 'roseaux') change('premierPlan', 'simple', 'climat'); }
    if (f.premierPlan === 'neige') { ote(c => CULTURE.includes(c), 'climat'); if (f.horizon === 'champs') change('horizon', 'plaine', 'climat'); if (f.sujet === 'champignon') change('sujet', 'aucun', 'climat'); }
    /* 5. look-alikes */
    ote(c => (JUMEAUX[f.horizon] || []).includes(c) || c === f.sujet, 'jumeaux');
    if ((JUMEAUX[f.horizon] || []).includes(f.sujet)) change('horizon', 'plaine', 'jumeaux');
    /* 6. too much: no smoke behind chimneys */
    if (f.ciel === 'fumees' && ['usine', 'train'].includes(f.sujet)) change('ciel', 'nuages', 'surcharge');
    if (f.ciel === 'pluie' && f.premierPlan === 'neige') change('ciel', 'nuages', 'climat');
    /* 7. ten different palettes */
    const vues = [], libres = Object.keys(PALETTES).filter(p => !(f.palettes || []).includes(p));
    f.palettes = (f.palettes || []).concat(Array(10).fill('')).slice(0, 10).map(p => { const q = PALETTES[p] && !vues.includes(p) ? p : libres.shift(); vues.push(q); return q; });
    return { fiche: f, notes };
  }

  const PLACES = [60, 165, 285, 395, 520, 625, 742, 1258, 1375, 1490, 1600, 1715, 1830, 1940];
  /** Draws the panorama of a sheet. No choice here: same sheet, same drawing. */
  function dessine(f) {
    const g = (f.graine || 1) * 97, r = alea(g), h = HORIZONS[f.horizon], s = SUJETS[f.sujet];
    const large = f.sujet === 'pont' || f.sujet === 'train', cote = r() < .5 ? -1 : 1;
    const astre = f.sansAstre ? -900 : s.vide ? CX + cote * 90 : CX + cote * 235;
    const comp = f.compagnons || [];
    let t = bandes(g) + CIELS[f.ciel].f(alea(g + 7), astre) + h.f(g, alea(g + 11));
    if (comp.length) t += PLACES.filter(x => !(large && Math.abs(x - CX) < 420)).map((x, i) => { const c = COMPAGNONS[comp[i % comp.length]]; return G(x + (r() - .5) * 40, BASE + 8 + r() * 16, .72 + r() * .42, c.f); }).join('');
    /* on water, a subject of the land gets an islet */
    if (h.eau && !s.vide && !s.eau) t += P(`M${CX - 290} 724Q${CX - 210} 676 ${CX} 676T${CX + 290} 724Z`, 'pres');
    t += G(CX, h.eau && s.eau ? BASE + 24 : BASE - 4, 1, s.f);
    if (h.dedans) return t + PREMIERS[f.premierPlan].f(g, alea(g + 17));
    if (!h.eau && !s.vide && f.sujet !== 'train' && f.sujet !== 'pont') t += P(`M${CX - 16} 692Q${CX - 74 * cote} 726 ${CX + 24 * cote} 756T${CX - 60 * cote} 900H${CX + 170 + 60 * cote}Q${CX + 150 * cote} 800 ${CX + 74 * cote} 750T${CX + 24} 692Z`, 'omb', 'opacity=".55"');
    t += h.eau ? vague(728, 12, g + 8, 'mil', 120) + suite(16, () => R(n(r() * L), n(742 + r() * 30), n(40 + r() * 70), 4, 'loin', 'rx="2"')) + vague(778, 14, g + 5, 'pres', 170) : houle(780, 16, g + 13, 'pres', 640);
    return t + PREMIERS[f.premierPlan].f(g, alea(g + 17));
  }

  /* one <symbol> per landscape; each picture is only a frame (<use>) and a palette */
  const symbole = (id, f) => `<symbol id="${id}" viewBox="0 0 ${L} ${H}" overflow="visible">${dessine(f)}</symbol>`;

  racine.Kit = { CIELS, HORIZONS, SUJETS, COMPAGNONS, PREMIERS, PALETTES, L, H, CX, encres, couleur, corrige, dessine, symbole };
})(window);
