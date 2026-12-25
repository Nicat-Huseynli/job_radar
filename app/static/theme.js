// Seçilmiş rejimi səhifə çəkilməzdən əvvəl qoyur ki, ekran yanıb-sönməsin.
document.documentElement.dataset.theme =
  localStorage.getItem("theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
