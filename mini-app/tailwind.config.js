/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        coach: {
          bg: "#0a0a0a",
          card: "#1a1a1a",
          accent: "#22c55e",
          "accent-dim": "#166534",
          text: "#fafafa",
          muted: "#a1a1aa",
        },
      },
    },
  },
  plugins: [],
};
