/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        primary: '#00A17D',
        secondary: {
          purple: '#2A1055',
          dark: '#3B3838',
          blue: '#575A88',
          red: '#da0101',
        },
      },
      fontFamily: {
        primary: ['Poppins', 'sans-serif'],
        secondary: ['Calibri', 'sans-serif'],
        logo: ['Montserrat', 'sans-serif'],
      },
    },
  },
  plugins: [],
}
