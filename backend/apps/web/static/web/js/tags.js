// Dietary / allergen tags (TB5): the same keys as the server's DIETARY_TAGS.
import { t } from "./i18n.js";

export const TAGS = [["veg", "🥦", "Vegetarian"], ["vegan", "🌱", "Vegan"], ["halal", "☪", "Halal"], ["spicy", "🌶", "Spicy"],
  ["gluten_free", "🌾", "Gluten free"], ["nuts", "🥜", "Contains nuts"], ["dairy", "🥛", "Contains dairy"],
  ["seafood", "🦐", "Contains seafood"], ["egg", "🥚", "Contains egg"], ["new", "✨", "New"]];
const BY_KEY = Object.fromEntries(TAGS.map((x) => [x[0], x]));

/** Small icons with the tag name as tooltip (known keys only, so nothing from the server is put in as HTML). */
export function tagIcons(tags) {
  const list = (tags || []).map((k) => BY_KEY[k]).filter(Boolean);
  return list.length ? `<span class="tag-icons">${list.map(([, icon, label]) => `<span title="${t(label)}" aria-label="${t(label)}">${icon}</span>`).join(" ")}</span>` : "";
}
