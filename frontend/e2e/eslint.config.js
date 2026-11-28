// Hanya memeriksa kesalahan yang merusak halaman saat dijalankan (mis. lupa import).
// Dijalankan otomatis oleh run.py.
import react from "eslint-plugin-react";
import globals from "globals";

export default [{
  files: ["**/*.{js,jsx}"],
  languageOptions: {
    ecmaVersion: "latest", sourceType: "module", globals: globals.browser,
    parserOptions: { ecmaFeatures: { jsx: true } },
  },
  linterOptions: { noInlineConfig: true },
  plugins: { react },
  rules: {
    "no-undef": "error", "no-dupe-keys": "error",
    "react/jsx-no-undef": "error", "react/jsx-uses-vars": "error", "react/jsx-uses-react": "error",
  },
}];
