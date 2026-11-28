/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: 'class',
  content: [
    './*.html',
    './articles/*.html',
    './blog/*.html',
    './authors/*.html',
  ],
  theme: {
    extend: {
      colors: {
        brand: '#C2410C',
      },
    },
  },
  plugins: [],
}
