/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx,ts,tsx}'],
  theme: {
    extend: {
      colors: {
        navy: {
          50:  '#f0f4f9',
          100: '#dce6f0',
          200: '#b8cde2',
          500: '#3a5f8a',
          700: '#1a3a5c',
          800: '#152e4a',
          900: '#0e1f33',
        },
      },
    },
  },
  plugins: [],
}
