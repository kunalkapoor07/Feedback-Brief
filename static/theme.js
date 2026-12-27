document.documentElement.dataset.theme = "light";
try {
  const choice = localStorage.getItem("feedback-brief-theme");
  if (choice === "dark" || choice === "light") document.documentElement.dataset.theme = choice;
} catch { /* Default remains light. */ }
