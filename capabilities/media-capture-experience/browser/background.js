const BRIDGE = "http://127.0.0.1:8765";

async function enqueue(url, mode = "video", quality = "best") {
  const stored = await chrome.storage.local.get("pairToken");
  if (!stored.pairToken) throw new Error("Open extension options and pair with your local capture app.");
  const response = await fetch(BRIDGE + "/enqueue", {
    method: "POST",
    headers: {"Authorization": "Bearer " + stored.pairToken,
              "Content-Type": "application/json"},
    body: JSON.stringify({url, mode, quality})
  });
  if (!response.ok) throw new Error("Local capture refused the link (" + response.status + ").");
  return await response.json();
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({id: "automation-media-page", title: "Save page media with Automation",
                              contexts: ["page", "video", "image"]});
  chrome.contextMenus.create({id: "automation-media-link", title: "Save linked media with Automation",
                              contexts: ["link"]});
});
chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const url = info.linkUrl || info.pageUrl || tab?.url;
  try {
    const result = await enqueue(url);
    chrome.notifications.create({
      type: "basic", iconUrl: "icon.png",
      title: "Automation Media Capture",
      message: "Queued media job " + result.job_id.slice(0, 8)
    });
  } catch (error) {
    chrome.notifications.create({
      type: "basic", iconUrl: "icon.png",
      title: "Media capture unavailable",
      message: String(error.message).slice(0, 160)
    });
  }
});
chrome.runtime.onMessage.addListener((request, _sender, reply) => {
  if (request?.action !== "enqueue") return false;
  enqueue(request.url, request.mode, request.quality)
    .then(packet => reply({ok: true, packet}))
    .catch(error => reply({ok: false, error: String(error.message)}));
  return true;
});
