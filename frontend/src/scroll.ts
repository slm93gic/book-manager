function scrollTargets() {
  return [document.scrollingElement, document.querySelector(".main"), document.querySelector(".list")];
}

export function scrollPageTop() {
  for (const node of scrollTargets()) {
    if (node instanceof HTMLElement) node.scrollTo({ top: 0, behavior: "auto" });
  }
}

export function scrollPageBottom() {
  for (const node of scrollTargets()) {
    if (node instanceof HTMLElement) node.scrollTo({ top: node.scrollHeight, behavior: "auto" });
  }
}
