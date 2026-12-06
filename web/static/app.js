// Progressive enhancement only: every form works without this script.
document.addEventListener("submit", function (event) {
  var form = event.target;

  // Confirm destructive actions.
  var message = form.getAttribute("data-confirm");
  if (message && !window.confirm(message)) {
    event.preventDefault();
    return;
  }

  // Tick a grocery item without reloading the page.
  if (form.hasAttribute("data-tick") && window.fetch) {
    event.preventDefault();
    var item = form.closest(".gitem");
    var flag = form.querySelector("input[name=checked]");
    var turningOn = flag.value === "1";
    fetch(form.action, {
      method: "POST",
      body: new URLSearchParams(new FormData(form)),
      headers: { "X-Requested-With": "fetch" },
      credentials: "same-origin",
    }).then(function (response) {
      if (!response.ok) { form.submit(); return; }
      // Reload so the item moves between "to buy" and "in the basket" and the counts stay right.
      window.location.reload();
    }).catch(function () { form.submit(); });
    item.classList.toggle("is-checked", turningOn);
  }
});
