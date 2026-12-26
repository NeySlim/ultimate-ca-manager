// Pictograms the mockup does not draw, in its style (24-unit paths, stroked at 1.6 by <Icon>).
// icons.js stays the mockup's verbatim; a name found there is never redrawn here.
// One drawing, one meaning: trash deletes, block revokes, refuse refuses, pause and play switch off and on,
// close closes or takes out of a form, edit changes, settings is the settings, renew renews, refresh reads or tries again,
// none is a state that is off.
export const PRODUCT_PATHS = {
  move:'<path d="M12 3v18M3 12h18M9 6l3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3m12-6 3 3-3 3"/>',
  restore:'<path d="M3 8h5V3m8 0v5h5M3 16h5v5m8 0v-5h5"/>',
  tag:'<path d="M3 4h8l10 10-7 7L4 11z"/><circle cx="8" cy="8.5" r="1"/>',
  equal:'<path d="M6 9h12M6 15h12"/>',
  unlink:'<path d="m9 7 2-2a4 4 0 0 1 6 6l-2 2M15 17l-2 2a4 4 0 0 1-6-6l2-2M4 4l16 16"/>',
  trash:'<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5m4-5v5"/>',
  edit:'<path d="M4 20l1-4L16 5l3 3L8 19l-4 1ZM13.5 7.5l3 3"/>',
  renew:'<path d="M20 11a8 8 0 0 0-14.5-3.5L4 9M4 4v5h5M4 13a8 8 0 0 0 14.5 3.5L20 15M20 20v-5h-5"/>',
  pause:'<path d="M9 5v14M15 5v14"/>',
  play:'<path d="M7 4l12 8-12 8V4Z"/>',
  unlock:'<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 7.6-1.7M12 15v2"/>',
  undo:'<path d="M9 5 4 10l5 5M4 10h10a5 5 0 0 1 0 10h-3"/>',
  refuse:'<circle cx="12" cy="12" r="9"/><path d="m9 9 6 6m0-6-6 6"/>',
  none:'<path d="M6 12h12"/>',
  checklist:'<path d="m4 6 1.5 1.5L8 5M4 13l1.5 1.5L8 12M4 20l1.5 1.5L8 19M12 6h8M12 13h8M12 20h8"/>',
  deploy:'<rect x="3" y="14" width="18" height="7" rx="1"/><path d="M12 3v8m-4-4 4 4 4-4M7 17.5h.01"/>',
  star:'<path d="m12 3 2.7 5.6 6.1.8-4.5 4.3 1.1 6.1-5.4-3-5.4 3 1.1-6.1L3.2 9.4l6.1-.8L12 3Z"/>',
  duplicate:'<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 5V3H3v13h2M14.5 11.5v6m-3-3h6"/>'
};
