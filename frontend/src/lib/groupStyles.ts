export interface GroupTheme {
  badge: string;
  dot: string;
  border: string;
  selectedCard: string;
  unselectedCard: string;
  text: string;
}

const PALETTES: GroupTheme[] = [
  {
    badge: 'bg-teal-50 text-teal-800 border-teal-300 ring-teal-400/20',
    dot: 'bg-teal-500',
    border: 'border-teal-300',
    selectedCard: 'border-teal-400 ring-2 ring-teal-400/30 bg-teal-50 text-teal-900',
    unselectedCard: 'border-teal-200 bg-white hover:border-teal-300 hover:bg-teal-50/40 text-teal-800',
    text: 'text-teal-800',
  },
  {
    badge: 'bg-amber-50 text-amber-900 border-amber-300 ring-amber-400/20',
    dot: 'bg-amber-500',
    border: 'border-amber-300',
    selectedCard: 'border-amber-400 ring-2 ring-amber-400/30 bg-amber-50 text-amber-900',
    unselectedCard: 'border-amber-200 bg-white hover:border-amber-300 hover:bg-amber-50/40 text-amber-800',
    text: 'text-amber-800',
  },
  {
    badge: 'bg-purple-50 text-purple-900 border-purple-300 ring-purple-400/20',
    dot: 'bg-purple-500',
    border: 'border-purple-300',
    selectedCard: 'border-purple-400 ring-2 ring-purple-400/30 bg-purple-50 text-purple-900',
    unselectedCard: 'border-purple-200 bg-white hover:border-purple-300 hover:bg-purple-50/40 text-purple-800',
    text: 'text-purple-800',
  },
  {
    badge: 'bg-rose-50 text-rose-900 border-rose-300 ring-rose-400/20',
    dot: 'bg-rose-500',
    border: 'border-rose-300',
    selectedCard: 'border-rose-400 ring-2 ring-rose-400/30 bg-rose-50 text-rose-900',
    unselectedCard: 'border-rose-200 bg-white hover:border-rose-300 hover:bg-rose-50/40 text-rose-800',
    text: 'text-rose-800',
  },
];

/** "Group 1" / "G1" / "A" → 0, "Group 2" / "B" → 1, … so neighbours differ. */
function groupIndex(name: string): number {
  const number = name.match(/\d+/);
  if (number) return Math.max(0, Number(number[0]) - 1);
  const letter = name.match(/(?:^|[\s_-])([a-z])$/i);
  if (letter) return letter[1].toLowerCase().charCodeAt(0) - 97;
  return [...name].reduce((sum, char) => sum + char.charCodeAt(0), 0);
}

export function getGroupColorTheme(name: string): GroupTheme {
  return PALETTES[groupIndex(name.trim()) % PALETTES.length];
}
