const url = document.getElementById("url");
const status = document.getElementById("status");
chrome.tabs.query({active: true, currentWindow: true}).then(tabs => {
  if (tabs[0]?.url?.startsWith("https://")) url.value = tabs[0].url;
});
const mode = document.getElementById("mode");
const quality = document.getElementById("quality");
function updateQualityAvailability() {
  const enabled = mode.value === "video" || mode.value === "hybrid";
  quality.disabled = !enabled;
  if (!enabled) quality.value = "best";
}
mode.addEventListener("change", updateQualityAvailability);
updateQualityAvailability();
document.getElementById("save").addEventListener("click", async () => {
  status.textContent = "Sending to the local queue...";
  const result = await chrome.runtime.sendMessage({
    action: "enqueue", url: url.value, mode: document.getElementById("mode").value,
    quality: document.getElementById("quality").value
  });
  status.textContent = result?.ok ? "Queued " + result.packet.job_id.slice(0, 8)
                                   : (result?.error || "Local bridge unavailable.");
});
