const field = document.getElementById("token");
const status = document.getElementById("status");
document.getElementById("save").addEventListener("click", async () => {
  const value = field.value.trim();
  if (value.length < 40) { status.textContent = "Invalid token."; return; }
  await chrome.storage.local.set({pairToken: value});
  field.value = "";
  status.textContent = "Saved locally. This extension can now queue captures.";
});
