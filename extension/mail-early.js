// Apply known mail ad slots before the main DOM scan, including in the inbox iframe.
(() => {
  const style = document.createElement("style");
  style.id = "ng-ff-mail-slots";
  style.textContent = `
    [data-promo-id="right-column-noads"],
    .advert-column.advert-column_native-scroll {
      display: none !important;
    }`;
  function apply(mode) {
    if (mode === "block") (document.head || document.documentElement).appendChild(style);
    else style.remove();
  }
  browser.storage.local.onChanged.addListener(changes => {
    if (changes.mode) apply(changes.mode.newValue);
  });
  browser.storage.local.get("mode").then(({ mode }) => apply(mode));
})();
