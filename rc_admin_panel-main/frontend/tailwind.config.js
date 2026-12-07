/** @type {import('tailwindcss').Config} */

// Colours of the track's main "DRIVER BEHAVIOUR TEST" screen (dark navy layout, opencv ui/combined.py).
// The shades the app already uses (slate-400, green-400, red-400, amber-300, white) are pointed at the
// same palette, so every page follows the track screen without renaming classes.
const theme = {
  bg: '#0B1526', //            page background
  headerTop: '#112648', //     header gradient (top)
  headerBottom: '#0C192E', //  header gradient (bottom)
  card: '#121F36', //          panels
  raised: '#1A2B47', //        hover / secondary buttons (between card and border)
  cardBorder: '#233756', //    card outlines
  inset: '#0A1424', //         input boxes, empty bars
  text: '#F8F8F8', //          main text
  label: '#98AAC0', //         captions
  dim: '#606E80', //           inactive / placeholders
  blue: '#3B82F6', //          primary accent
  blueDeep: '#1D4ED8', //      primary hover
  cyan: '#38BDF8', //          driver chip
  green: '#22C55E', //         start / online / finish
  red: '#EF4444', //           stop / overtime / errors
  amber: '#F59E0B', //         last 10 s / warnings / offline
}

export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        brand: { DEFAULT: theme.blue, dark: theme.blueDeep },
        ink: { 950: theme.inset, 900: theme.bg, 800: theme.card, 700: theme.raised, 600: theme.cardBorder },
        header: { top: theme.headerTop, bottom: theme.headerBottom },
        cyan: { DEFAULT: theme.cyan },
        white: theme.text,
        slate: { 400: theme.label, 500: theme.dim },
        green: { 400: theme.green },
        red: { 400: theme.red, 500: theme.red },
        amber: { 300: theme.amber, 500: theme.amber },
      },
      fontFamily: { display: ['"Segoe UI"', 'system-ui', 'sans-serif'] },
      keyframes: {
        pop: { '0%': { transform: 'scale(1.6)', opacity: '0' }, '30%': { opacity: '1' }, '100%': { transform: 'scale(1)', opacity: '1' } },
      },
      animation: { pop: 'pop 0.6s ease-out' },
    },
  },
  plugins: [],
}
