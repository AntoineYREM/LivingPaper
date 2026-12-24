/* The three scenes drawn by hand for the books shipped with the application, with the pieces of both kits. Each function gives the
   content of a frame 700 wide (x from 650 to 1350) and 900 high. Loaded after landscapes.js and figures.js. */
(function (racine) {
  const FICHES = {
    cyrano: { nez: 'grand', cheveux: 'boucles', chapeau: 'feutre', col: 'rabat', dos: 'capeEpee', garni: 'echarpe', objet: 'lettres', bas: 'bottes' },
    roxane: { corps: 'fin', nez: 'court', cheveux: 'chignon', col: 'dentelle', garni: 'ceinture', objet: 'eventail', tissu: 'toit', accent: 'lum' },
    alice: { corps: 'enfant', taille: .86, nez: 'court', cheveux: 'longs', chapeau: 'ruban', col: 'claudine', garni: 'tablier', objet: 'champignon', bas: 'jupe', teinte: 'lum' },
    chat: { tete: 'chat', corps: 'assise', peau: 'toit', col: 'aucun', garni: 'rayures', objet: 'aucun' },
    chapelier: { nez: 'busque', cheveux: 'fous', chapeau: 'haut', col: 'papillon', garni: 'boutons', objet: 'tasse', coiffe: 'mur', accent: 'toit' },
    lievre: { tete: 'lapin', peau: 'pres', corps: 'droit', taille: .92, col: 'foulard', garni: 'boutons', objet: 'theiere', tissu: 'mil' },
    loir: { tete: 'loir', taille: .68, corps: 'rond', col: 'claudine', garni: 'boutons', objet: 'tasse' },
    emma: { corps: 'fin', nez: 'droit', cheveux: 'bandeaux', chapeau: 'capeline', col: 'dentelle', garni: 'ceinture', objet: 'ombrelle', teinte: 'mil' }
  };
  function fabrique(K, Perso) {
    const v = c => `var(--${c})`, n = x => Math.round(x * 100) / 100;
    const R = (x, y, w, h, f, o = '') => `<rect x="${n(x)}" y="${n(y)}" width="${w}" height="${h}" fill="${v(f)}" ${o}/>`;
    const C = (x, y, r, f, o = '') => `<circle cx="${n(x)}" cy="${n(y)}" r="${n(r)}" fill="${v(f)}" ${o}/>`;
    const E = (x, y, a, b, f, o = '') => `<ellipse cx="${n(x)}" cy="${n(y)}" rx="${a}" ry="${b}" fill="${v(f)}" ${o}/>`;
    const P = (d, f, o = '') => `<path d="${d}" fill="${v(f)}" ${o}/>`;
    const T = (d, f, w = 3, o = '') => `<path d="${d}" fill="none" stroke="${v(f)}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round" ${o}/>`;
    const G = (x, y, s, t) => `<g transform="translate(${n(x)} ${n(y)}) scale(${s})">${t}</g>`;
    const suite = (k, f) => Array.from({ length: k }, (_, i) => f(i)).join('');
    const alea = g => () => { g = (g + 0x6D2B79F5) | 0; let t = Math.imul(g ^ g >>> 15, 1 | g); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
    const ogive = (x, y, w, h, f) => P(`M${n(x - w / 2)} ${y}V${n(y - h + w / 2)}A${n(w / 2)} ${n(w / 2)} 0 0 1 ${n(x + w / 2)} ${n(y - h + w / 2)}V${y}Z`, f);
    const ciel = (y2, y3) => R(600, 0, 800, 900, 's1') + P(`M600 ${y2}Q720 ${y2 - 26} 840 ${y2}T1080 ${y2}T1400 ${y2 - 6}V900H600Z`, 's2') + P(`M600 ${y3}Q760 ${y3 - 24} 900 ${y3}T1180 ${y3 - 4}T1400 ${y3}V900H600Z`, 's3');
    const nuage = (x, y, s, f) => G(x, y, s, P('M-95 0Q-100-26-70-28Q-62-58-28-52Q-8-82 26-60Q58-70 66-38Q98-36 95 0Z', f));
    const terre = (d, f = 'sol') => P(d + 'V900H600Z', f);
    const feuillage = (l, f) => l.map(([x, y, r]) => C(x, y, r, f)).join('');
    const H = K.HORIZONS, Q = K.COMPAGNONS, B = K.PREMIERS, S = K.SUJETS;

    return {
      /* under the balcony: Roxane above in the light; Cyrano below, his nose against the moon, a letter in hand */
      balcon: () => {
        const r = alea(8);
        return ciel(300, 520) + suite(46, i => C(660 + r() * 400, 60 + r() * 360, i % 6 ? 1.9 : 3.4, 'a', `opacity="${i % 3 ? '.6' : '.95'}"`)) +
          C(846, 452, 158, 's3', 'opacity=".55"') + C(846, 452, 118, 'a') + C(812, 410, 15, 'lum', 'opacity=".5"') + C(888, 398, 9, 'lum', 'opacity=".5"') + C(908, 500, 20, 'lum', 'opacity=".5"') + C(790, 494, 9, 'lum', 'opacity=".5"') +
          H.toits.f(23, alea(23)) + G(700, 724, 1.2, Q.rond.f) + G(660, 742, .95, Q.rond.f) +
          /* the front */
          R(1062, 0, 340, 790, 'mur') + R(1288, 0, 120, 790, 'omb') + R(1062, 736, 340, 60, 'omb') + suite(11, i => R(1062 + (i % 2) * 22, 30 + i * 66, 36, 14, 'omb')) + suite(5, i => R(1232 - (i % 2) * 18, 560 + i * 44, 30, 11, 'omb', 'opacity=".75"')) +
          /* the window and its light */
          ogive(1190, 474, 158, 318, 'omb') + ogive(1190, 474, 138, 304, 'lum') + P('M1121 474V239A69 69 0 0 1 1190 170V474Z', 'a', 'opacity=".45"') + T('M1190 172V470M1124 300H1256', 'mur', 5) +
          P('M1098 470V196Q1098 160 1116 140V470ZM1282 470V196Q1282 160 1264 140V470Z', 'toit') +
          Perso.debout(FICHES.roxane, { x: 1172, y: 472, echelle: 1.02, miroir: true, pose: 'tend' }) +
          /* the balcony */
          P('M1072 488H1106Q1102 534 1066 556V488ZM1300 488H1266Q1270 534 1306 556V488Z', 'omb') + R(1036, 470, 306, 19, 'sol') + R(1030, 388, 318, 11, 'sol') + suite(15, i => P(`M${1042 + i * 20.500} 399H${1047 + i * 20.500}Q${1054 + i * 20.500} 432 ${1047 + i * 20.500} 470H${1042 + i * 20.500}Q${1035 + i * 20.500} 432 ${1042 + i * 20.500} 399Z`, 'sol')) +
          /* the ivy */
          T('M1078 800C1050 700 1096 640 1070 560S1056 452 1044 392M1070 600C1104 580 1110 548 1140 536', 'pres', 9) + [[1076, 768], [1058, 742], [1086, 716], [1070, 690], [1092, 664], [1066, 636], [1088, 608], [1060, 584], [1080, 556], [1050, 530], [1068, 502], [1112, 566], [1136, 540], [1044, 470], [1060, 440], [1036, 412], [1056, 392]].map(([x, y], i) => G(x, y, 1, `<g transform="rotate(${(i * 67) % 120 - 60})">${P('M0-17Q17-12 13 3Q8 14 0 17Q-8 14-13 3Q-17-12 0-17Z', i % 4 === 2 ? 'mil' : 'pres')}</g>`) + (i % 5 === 1 ? C(x + 11, y + 6, 9, 'toit') + C(x + 11, y + 6, 3.4, 'lum') : '')).join('') +
          ogive(1206, 790, 96, 186, 'omb') + ogive(1206, 790, 80, 176, 'sol') + C(1230, 712, 4.5, 'lum') +
          /* the paving */
          R(600, 778, 800, 130, 'pres') + P('M1062 778H1400V806H1040Z', 'sol', 'opacity=".4"') + suite(30, i => R(640 + (i % 10) * 76 + (Math.floor(i / 10) % 2) * 34, 792 + Math.floor(i / 10) * 19, 48, 6, 'sol', 'opacity=".42" rx="3"')) +
          E(872, 842, 128, 13, 'sol', 'opacity=".55"') +
          Perso.debout(FICHES.cyrano, { x: 862, y: 842, echelle: 1.68, pose: 'leve' }) +
          terre('M600 858Q700 836 800 852T1020 858T1240 850T1400 856') + feuillage([[646, 842, 34], [684, 858, 26], [1340, 846, 30], [1306, 860, 22]], 'sol');
      },
      /* the tea party: the table under the tree, Alice arriving, the cat above everybody */
      gouter: () => {
        const tasse = (x, y, s, c) => G(x, y, s, E(0, 1, 19, 4, 'omb') + P('M-14-18H14Q14 0 0 0T-14-18Z', c) + T('M14-14q9 1 0 9', c, 3) + E(0, -18, 14, 3, 'mur'));
        const theiere = (x, y, s, c) => G(x, y, s, E(0, 1, 30, 5, 'omb') + T('M-24-14Q-46-18-39-36T-19-36', c, 6) + P('M18-13L44-42 36-44 16-27Z', c) + E(0, -21, 28, 22, c) + P('M-20-34Q-8-44 8-41Q-10-34-18-22Z', 'mur', 'opacity=".35"') + E(0, -41, 14, 4, 'sol') + C(0, -48, 5, 'sol'));
        const lampion = (x, y, c) => T(`M${x} ${y - 16}V${y}`, 'sol', 2.6) + E(x, y + 15, 14, 17, c) + E(x, y + 15, 5, 17, 'mur', 'opacity=".35"') + R(x - 7, y - 3, 14, 5, 'sol') + R(x - 6, y + 29, 12, 4, 'sol');
        return ciel(320, 470) + C(834, 398, 92, 'mur', 'opacity=".35"') + C(834, 398, 66, 'a') + nuage(742, 300, .62, 'mur') + H.collines.f(6, alea(6)) +
          G(690, 700, 1.02, Q.champignon.f) + G(1010, 672, .5, Q.champignon.f) +
          /* the tree */
          P('M1148 790Q1186 600 1150 430L1120 372H1290L1262 440Q1236 600 1284 790Z', 'pres') + P('M1230 790Q1206 600 1230 440L1262 440Q1236 600 1284 790Z', 'sol', 'opacity=".4"') + T('M1172 470Q1100 414 960 402M1236 452Q1290 420 1370 408', 'pres', 24) + T('M1010 404Q990 380 962 372', 'pres', 9) +
          feuillage([[1040, 170, 104], [1160, 130, 122], [1290, 160, 126], [1360, 270, 100], [1240, 270, 112], [1108, 270, 84]], 'pres') + feuillage([[1030, 150, 70], [1160, 100, 84], [1300, 130, 86], [1356, 250, 62]], 'mil') + feuillage([[1012, 130, 34], [1144, 72, 42], [1290, 100, 44]], 'loin') +
          Perso.debout(FICHES.chat, { x: 1036, y: 396, echelle: 1.02, miroir: true }) +
          /* the paper lanterns */
          T('M600 262Q760 356 962 374', 'sol', 3) + lampion(668, 318, 'toit') + lampion(742, 350, 'lum') + lampion(900, 386, 'toit') +
          /* the guests, behind the table */
          Perso.debout(FICHES.lievre, { x: 1026, y: 852, echelle: 1.3, miroir: true }) +
          Perso.debout(FICHES.loir, { x: 1130, y: 806, echelle: 1.34, objet: 'aucun' }) +
          Perso.debout(FICHES.chapelier, { x: 1290, y: 846, echelle: 1.42, miroir: true, pose: 'parle' }) +
          /* the table */
          P('M842 688H1400V724H820Z', 'mur') + P('M842 688H1400V692H840Z', 'omb') + P('M820 724H1400V818Q1380 836 1346 820T1276 820 1206 820 1136 820 1066 820 996 820 926 820 856 820L812 828Z', 'mur') + P('M820 724H1400V730H819Z', 'omb') + P('M812 828Q834 836 856 820T926 820 996 820 1066 820 1136 820 1206 820 1276 820 1346 820Q1380 836 1400 818V804Q1376 820 1346 805T1276 805 1206 805 1136 805 1066 805 996 805 926 805 856 805L815 812Z', 'toit') + suite(8, i => T(`M${890 + i * 70} 738Q${884 + i * 70} 768 ${890 + i * 70} 796`, 'omb', 4)) +
          theiere(1180, 717, 1.3, 'lum') + theiere(1010, 712, 1.05, 'toit') + tasse(1078, 716, 1.3, 'pres') + tasse(1098, 700, 1.1, 'lum') + G(1322, 716, 1, E(0, 0, 46, 7, 'omb') + P('M-34-3V-26Q0-36 34-26V-3Z', 'lum') + P('M-36-24Q-36-46 0-48T36-24Q27-12 18-24 9-10 0-24-9-10-18-24-27-12-36-24Z', 'toit') + C(0, -54, 7, 'mur')) + tasse(1250, 720, 1.2, 'toit') +
          /* the front: grass, flowers, Alice */
          terre('M600 838Q720 806 860 830T1110 838T1400 826', 'mil') + E(838, 868, 92, 11, 'sol', 'opacity=".5"') + B.fleurs.f(4, alea(9)) +
          Perso.debout(FICHES.alice, { x: 838, y: 868, echelle: 2.12, objet: 'aucun', pose: 'parle' }) + terre('M600 874Q760 858 900 872T1180 870T1400 874');
      },
      /* the hill: Emma watches the road that leaves for the town */
      hauteur: () => {
        const diligence = P('M-60-14V-66Q-58-78-40-78H34Q52-76 54-50V-14Z', 'toit') + R(-46, -64, 24, 24, 'lum') + R(-14, -64, 24, 24, 'lum') + R(18, -64, 24, 24, 'lum') + R(-52, -90, 40, 12, 'sol', 'rx="3"') + R(-6, -86, 26, 8, 'pres', 'rx="3"') + [-38, 34].map(x => C(x, -8, 17, 'sol') + C(x, -8, 6, 'lum')).join('') + P('M60-34Q80-50 110-44L126-68 142-58 134-48 126-46 122-22 126 6H118L112-16H82L76 6H68L70-20Z', 'sol');
        const r = alea(5);
        return ciel(330, 500) + C(1166, 470, 176, 'a', 'opacity=".2"') + C(1166, 470, 128, 'a', 'opacity=".34"') + C(1166, 470, 84, 'a') +
          nuage(1262, 330, .74, 'mur') + nuage(706, 420, .62, 'mur') + nuage(1040, 262, .46, 'mur') + R(1040, 498, 190, 7, 's3', 'rx="3"') + R(1120, 524, 160, 6, 's3', 'rx="3"') +
          T('M1010 372q9-7 17 3q8-12 17-3M1050 392q7-6 13 2q6-9 13-2M982 400q6-5 11 2q5-8 11-2', 'sol', 3) +
          P('M600 622Q700 566 820 604T1040 590T1240 596T1400 580V900H600Z', 'loin', 'opacity=".55"') + H.champs.f(8, alea(8)) +
          G(1150, 672, .56, S.clocher.f) + [[960, 684, .5], [992, 688, .62], [1296, 690, .74], [1330, 696, .92], [676, 700, .66], [712, 704, .8]].map(([x, y, s]) => G(x, y, s, Q.peuplier.f)).join('') +
          /* the road */
          P('M1098 684Q1040 704 1108 726T1216 772Q1262 812 1180 900H1390Q1396 806 1286 758T1150 706Q1126 694 1122 684Z', 's3') + P('M1098 684Q1040 704 1108 726T1216 772Q1262 812 1180 900H1204Q1290 812 1236 768T1120 722Q1066 704 1110 684Z', 'mur', 'opacity=".5"') +
          G(1196, 758, .7, diligence) + G(1072, 764, .72, Q.meule.f) + G(1010, 752, .5, Q.meule.f) +
          B.bles.f(5, alea(5)) +
          /* the hill and its grass */
          P('M600 806Q730 758 880 786T1096 862T1230 900H600Z', 'pres') + E(876, 822, 150, 13, 'sol', 'opacity=".45"') + 
          Perso.debout(FICHES.emma, { x: 864, y: 822, echelle: 1.66 }) +
          terre('M600 838Q740 812 880 836T1140 872T1400 858') + suite(34, i => { const x = 640 + i * 21 + r() * 10, y = 836 + Math.max(0, (x - 900) * .1), h = 16 + r() * 30, p = -8 + r() * 22; return P(`M${n(x - 5)} ${n(y + 16)}Q${n(x)} ${n(y - h * .5)} ${n(x + p)} ${n(y - h)}Q${n(x + 5)} ${n(y - h * .4)} ${n(x + 6)} ${n(y + 16)}Z`, 'sol'); });
      }
    };
  }
  racine.Scenes = fabrique(racine.Kit, racine.Perso);
})(window);
