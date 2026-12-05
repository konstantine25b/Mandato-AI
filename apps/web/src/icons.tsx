// Thin line icons (1.5px, currentColor) from lucide-react; each product gets one by what it is.
import { BookOpen, Blocks, Dumbbell, Headphones, House, KeyRound, Laptop, Radar, type LucideIcon, Package, Smartphone, Speaker, Watch } from "lucide-react";

const GROUPS: [LucideIcon, string[]][] = [
  [Headphones, ["headphones"]], [Speaker, ["speaker"]], [Watch, ["smartwatch", "fitness_band", "wrist_watch"]],
  [Laptop, ["laptop", "tablet", "monitor"]], [Smartphone, ["smartphone"]], [BookOpen, ["book", "e_reader", "notebook", "ebook"]], [Headphones, ["audiobook"]], [KeyRound, ["software", "game_code"]], [Radar, ["api_call"]],
  [Blocks, ["board_game", "construction_set", "rc_car", "drone", "toy_plane", "puzzle", "plush_toy", "doll"]],
  [Dumbbell, ["ball", "yoga_mat", "dumbbells", "water_bottle", "bicycle", "scooter", "tent", "racket"]],
  [House, ["kettle", "coffee_maker", "desk_lamp", "blender", "vacuum_cleaner", "air_fryer", "iron", "microwave", "cookware", "bedding", "towels"]],
];
const BY_TYPE = new Map<string, LucideIcon>(GROUPS.flatMap(([icon, types]) => types.map((t) => [t, icon] as const)));

/** Anything without a picture of its own is a neutral parcel, never a phone. */
export function ProductIcon({ type, size = 26 }: { type?: string; size?: number }) {
  const Icon = BY_TYPE.get(type ?? "") ?? Package;
  return <span className="tile-icon" aria-hidden><Icon size={size} /></span>;
}
