(() => {
  let theme;
  try {theme=localStorage.getItem("hudoor-appearance")}catch{}
  document.documentElement.dataset.theme=theme==="dark" || (!theme && matchMedia("(prefers-color-scheme: dark)").matches) ? "dark" : "light";
})();
