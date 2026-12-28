// What a plan, or a search's Stats, says about its size. Some sites give no file size for
// their posts: those have no total to show, and "up to 0 B" would pass for a save that
// takes no room.

import { h, bytes, num } from "../core/dom.js";
import { t, tn } from "../core/i18n.js";

/** "671 posts, up to 690 MB.", with how many were left out as saved before. `p` is a plan:
 * {posts, bytes, unsized}, `unsized` counting the posts whose size the site doesn't give. */
export function planLede(p, before = 0) {
  const words = { size: bytes(p.bytes), before: num(before) };
  if (p.unsized && p.unsized < p.posts) {
    return before
      ? tn("{n} post, up to {size} for those with a known size, leaving out {before} saved here before.",
        "{n} posts, up to {size} for those with a known size, leaving out {before} saved here before.", p.posts, words)
      : tn("{n} post, up to {size} for those with a known size.",
        "{n} posts, up to {size} for those with a known size.", p.posts, words);
  }
  if (p.unsized) {
    return before
      ? tn("{n} post, of unknown size, leaving out {before} saved here before.",
        "{n} posts, of unknown size, leaving out {before} saved here before.", p.posts, words)
      : tn("{n} post, of unknown size.", "{n} posts, of unknown size.", p.posts);
  }
  return before
    ? tn("{n} post, up to {size}, leaving out {before} saved here before.",
      "{n} posts, up to {size}, leaving out {before} saved here before.", p.posts, words)
    : tn("{n} post, up to {size}.", "{n} posts, up to {size}.", p.posts, words);
}

/** Why the size isn't known, and what that means for the disk; null when it is known. */
export function sizeNote(p) {
  if (!p.unsized) return null;
  return h("p.muted", p.unsized >= p.posts
    ? t("The site doesn't give file sizes, so BooruLab can't check first that these fit on your disk.")
    : tn("The site gives no size for {n} of them, so BooruLab can't check first that they all fit on your disk.",
      "The site gives no size for {n} of them, so BooruLab can't check first that they all fit on your disk.", p.unsized));
}

/** What Stats says of posts whose site gives no size for some, or for any. */
export function partSized(s) {
  return s.unsized < s.posts
    ? tn("{n} post, {size} for those with a known size.", "{n} posts, {size} for those with a known size.",
      s.posts, { size: bytes(s.bytes) })
    : tn("{n} post, of unknown size.", "{n} posts, of unknown size.", s.posts);
}

/** A batch's size in a table's cell. */
export function sizeCell(b) {
  if (!b.unsized) return bytes(b.bytes);
  return b.unsized >= b.posts ? "?" : `${bytes(b.bytes)} + ?`;
}
