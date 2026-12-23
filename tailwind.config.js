/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./frontend/**/*.{html,js}"],
  theme: {
    extend: {
      // One warm hue (HSL 24) for the entire system. Status uses lightness and
      // shape, never a second hue, and every label spells out what it means.
      colors: {
        base: "#FCF7F3",
        panel: "#0F0C0A",
        raised: "#1B1613",
        "raised-2": "#26201C",
        hair: "#352D27",
        ink: "#FBF4EF",
        mute: "#C9BAB1",
        faint: "#A7968B",
        amber: "#FF751A",
        "amber-hi": "#FF9D5C",
        teal: "#F8BD96", // validated tone
        rose: "#FF9D5C", // urgent / rejected tone
        neon: "#FFA970", // leaderboard score bars
        ember: "#8E3F0B",
        "ember-line": "#C65910",
        glass: "rgba(15, 12, 10, 0.9)",
      },
      fontFamily: {
        display: ["'Michroma'", "sans-serif"],
        sans: ["'Space Grotesk'", "sans-serif"],
        mono: ["'Fira Code'", "ui-monospace", "monospace"],
      },
      borderRadius: {
        DEFAULT: "8px",
        sm: "6px",
        md: "10px",
        lg: "12px",
        xl: "16px",
        "2xl": "20px",
        full: "9999px",
      },
      boxShadow: {
        soft: "0 8px 24px rgba(142, 63, 11, 0.14)",
        warm: "0 20px 52px rgba(142, 63, 11, 0.28)",
        accent: "0 10px 28px rgba(142, 63, 11, 0.34)",
      },
    },
  },
  plugins: [],
};
