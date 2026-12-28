/** Which files of a folder are the story: the card, and the chat that belongs to it. */
export function pickOf(names) {
  const find = (...tests) => tests.reduce((got, re) => got || names.find(n => re.test(n)), '') || ''
  const card = find(/^card\.png$/i, /\.png$/i, /^(?!bundle|raw|package|settings).*\.json$/i), chat = find(/^chat\.jsonl$/i, /\.jsonl$/i)
  return { card: card || chat, chat: card ? chat : '' }
}
