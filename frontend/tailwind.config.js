/** DepositIQ design tokens, taken from the Alder design system.
 *  Colours are CSS variables (see styles/input.css) so light and dark mode share one class name. */
const v = (name) => `var(--${name})`;

module.exports = {
  darkMode: 'class',
  content: ['./public/index.html', './public/app.js', './public/admin.html', './public/admin.js'],
  theme: {
    extend: {
      colors: {
        primary: v('primary'), 'on-primary': v('on-primary'), 'primary-container': v('primary-container'),
        secondary: v('secondary'), 'secondary-container': v('secondary-container'),
        'on-secondary-container': v('on-secondary-container'),
        'tertiary-container': v('tertiary-container'), 'on-tertiary-container': v('on-tertiary-container'),
        'error-container': v('error-container'), 'on-error-container': v('on-error-container'),
        'warn-container': v('warn-container'), 'on-warn-container': v('on-warn-container'),
        surface: v('surface'), card: v('card'), panel: v('panel'), chip: v('chip'), 'chip-hover': v('chip-hover'),
        track: v('track'), ink: v('ink'), muted: v('muted'), outline: v('outline'), line: v('line'),
        scrim: v('scrim'),
        'h-strong': v('h-strong'), 'h-strong-c': v('h-strong-c'), 'on-h-strong': v('on-h-strong'),
        'h-sound': v('h-sound'), 'h-sound-c': v('h-sound-c'), 'on-h-sound': v('on-h-sound'),
        'h-watch': v('h-watch'), 'h-watch-c': v('h-watch-c'), 'on-h-watch': v('on-h-watch'),
        'h-weak': v('h-weak'), 'h-weak-c': v('h-weak-c'), 'on-h-weak': v('on-h-weak'),
        'h-unknown': v('h-unknown'), 'h-unknown-c': v('h-unknown-c'), 'on-h-unknown': v('on-h-unknown'),
      },
      borderRadius: { sm: '6px', DEFAULT: '10px', md: '10px', lg: '16px', xl: '24px', full: '9999px' },
      fontFamily: {
        display: ['Newsreader', 'Georgia', 'serif'],
        body: ['Lato', 'system-ui', 'sans-serif'],
        mono: ['"Spline Sans Mono"', 'ui-monospace', 'monospace'],
      },
      fontSize: {
        'display-lg': ['56px', { lineHeight: '62px', letterSpacing: '-1.1px', fontWeight: '500' }],
        'display-sm': ['34px', { lineHeight: '40px', letterSpacing: '-0.5px', fontWeight: '500' }],
        'display-md': ['40px', { lineHeight: '46px', letterSpacing: '-0.6px', fontWeight: '500' }],
        'headline-lg': ['32px', { lineHeight: '38px', letterSpacing: '-0.4px', fontWeight: '600' }],
        'headline-md': ['24px', { lineHeight: '30px', letterSpacing: '-0.2px', fontWeight: '600' }],
        'title-lg': ['20px', { lineHeight: '28px', fontWeight: '700' }],
        'title-md': ['16px', { lineHeight: '24px', letterSpacing: '0.1px', fontWeight: '700' }],
        'body-lg': ['17px', { lineHeight: '26px' }],
        'body-md': ['15px', { lineHeight: '22px', letterSpacing: '0.1px' }],
        'label-lg': ['14px', { lineHeight: '20px', letterSpacing: '0.2px', fontWeight: '700' }],
        'label-sm': ['12px', { lineHeight: '16px', letterSpacing: '0.4px', fontWeight: '700' }],
        'mono-lg': ['22px', { lineHeight: '28px', letterSpacing: '-0.3px', fontWeight: '600' }],
        'mono-md': ['14px', { lineHeight: '20px', fontWeight: '500' }],
        'mono-sm': ['12px', { lineHeight: '16px', letterSpacing: '0.2px', fontWeight: '500' }],
      },
      spacing: { section: '64px' },
      transitionDuration: { state: '120ms', enter: '240ms' },
    },
  },
};
