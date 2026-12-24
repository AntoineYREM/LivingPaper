/* Draws the pictures of a page. The page writes the words (web/drawings.py) on an empty element with a palette class:
     <span class="view ink-cobalt" data-draw="portrait" data-landscape="{...}" data-figure="{...}" data-place="0"></span>
   data-draw: slice (a piece of the panorama, with its character), portrait (wider), scene (the large picture of a home page), view
   (the picture of a page heading), avatar (the head alone), seat and place (the chat). A picture is drawn when it is about to be seen. Pictures are decoration:
   the words of the page say everything, and without JavaScript the element keeps the colors of its palette. */
(() => {
  'use strict';

  const { Kit, Perso, Scenes } = window;
  const plates = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  plates.setAttribute('aria-hidden', 'true');
  plates.setAttribute('class', 'plates');
  document.body.append(plates);

  /* One <symbol> for each landscape of the page: its pictures are frames of the same drawing. */
  const known = new Map();
  const landscape = (sheet) => {
    const key = JSON.stringify(sheet);
    if (!known.has(key)) {
      const id = `landscape-${known.size}`;
      known.set(key, id);
      plates.insertAdjacentHTML('beforeend', Kit.symbole(id, { ...Kit.corrige(sheet).fiche, sansAstre: sheet.sansAstre }));
    }
    return `<use href="#${known.get(key)}" width="${Kit.L}" height="${Kit.H}"/>`;
  };

  const frame = (x, width, content) =>
    `<svg viewBox="${x} 0 ${width} ${Kit.H}" preserveAspectRatio="xMidYMax slice" aria-hidden="true" focusable="false">${content}</svg>`;

  const KINDS = {
    /* Ten characters share the panorama; when there are fewer, each one gets a wider piece and the band keeps its height. */
    slice: (d) => {
      const width = Math.min(Kit.L, Math.max(200, Math.round(440 * d.shape)));
      const x = Math.min(Kit.L - width, d.place * width);
      return frame(x, width, landscape(d.landscape) + Perso.debout(d.figure, { x: x + width * 0.48, y: 832, echelle: 1.12 }));
    },
    portrait: (d) => {
      const x = Math.min(Kit.L - 300, Math.max(0, d.place * 200 - 50));
      return frame(x, 300, landscape(d.landscape) + Perso.debout(d.figure, { x: x + 144, y: 842, echelle: 1.3 }));
    },
    scene: (d) =>
      Object.hasOwn(Scenes, d.scene)
        ? frame(650, 700, Scenes[d.scene]())
        : frame(650, 700, landscape(d.landscape) + Perso.debout(d.figure, { x: 836, y: 850, echelle: 1.75 })),
    /* The frame has the shape of its element, narrow on a phone, and always holds the character. */
    view: (d) => {
      const width = Math.min(1500, Math.max(360, Kit.H * d.shape));
      return frame(Math.round(Math.max(0, 760 - width * 0.42)), Math.round(width), landscape(d.landscape) + Perso.debout(d.figure, { x: 750, y: 856, echelle: 1.6 }));
    },
    avatar: (d) => Perso.avatar(d.figure),
    /* The chat: someone seated at a table, and the place behind, without its sun (it is behind the head) and with the subject of the
       book beside the character. On a phone, the whole panorama, without the top of its sky. */
    seat: (d) => Perso.assis(d.figure),
    place: (d) => {
      const land = landscape({ ...d.landscape, sansAstre: true });
      return window.matchMedia('(max-width: 51rem)').matches ? frame(0, 1540, land).replace('0 0 1540 900', '0 340 1540 560') : frame(610, 1330, land);
    },
  };

  const draw = (element) => {
    const { draw: kind, landscape: land, figure, place, scene } = element.dataset;
    if (!Object.hasOwn(KINDS, kind) || element.firstElementChild) {
      return;
    }
    element.innerHTML = KINDS[kind]({ landscape: JSON.parse(land || '{}'), figure: JSON.parse(figure || '{}'), place: Number(place) || 0, scene, shape: element.clientWidth / element.clientHeight || 1 });
  };

  const seen = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (entry.isIntersecting) {
          seen.unobserve(entry.target);
          draw(entry.target);
        }
      }
    },
    { rootMargin: '600px' },
  );
  const drawAll = (root) => {
    for (const element of root.querySelectorAll('[data-draw]')) {
      seen.observe(element);
    }
  };

  window.Drawings = { draw, drawAll, frame, landscape };
  drawAll(document);
})();
