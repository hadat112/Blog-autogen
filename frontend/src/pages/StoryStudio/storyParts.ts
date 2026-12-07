/** Local preview for older saved stories; never rewrites their stored text. */
export function legacyFirstPart(story: string): string {
  const words = Array.from(story.matchAll(/\S+/gu));
  if (words.length < 3) return story;
  const target = Math.min(1000, Math.max(1, Math.floor(words.length * 2 / 3)));
  const endOfWord = (position: number) => words[position - 1].index! + words[position - 1][0].length;
  const preferred = endOfWord(target);
  const lower = endOfWord(Math.max(1, Math.floor(target * .8)));
  const upper = endOfWord(Math.min(words.length - 1, Math.max(1, Math.floor(target * 1.2))));
  const boundaries = Array.from(story.matchAll(/\n\s*\n|[.!?…]["'’”»)]*(?=\s|$)/gu))
    .map(match => match.index! + (match[0].startsWith('\n') ? 0 : match[0].length))
    .filter(position => position >= lower && position <= upper)
    .sort((a, b) => Math.abs(a - preferred) - Math.abs(b - preferred));
  return story.slice(0, boundaries[0] ?? preferred).trimEnd();
}
