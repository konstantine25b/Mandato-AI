/** Partner and rail marks. Only an official file dropped into assets/brands/<brand>/ is ever shown, unaltered.
 *  Without one the text label stands alone: a logo is never drawn or recreated here. */
const FILES = import.meta.glob("./assets/brands/*/*.{svg,png}", { eager: true, query: "?url", import: "default" }) as Record<string, string>;

export type Brand = "solana" | "tbc";

/** For solana the logomark is preferred over a wordmark; a file with "dark" in its name is used on the night theme. */
export function logoUrl(brand: Brand, night = false): string | undefined {
  const found = Object.keys(FILES).filter((k) => k.includes(`/brands/${brand}/`)).sort();
  const themed = found.filter((k) => /dark|white/i.test(k) === night);
  const pool = themed.length ? themed : found;
  return FILES[pool.find((k) => /mark|icon/i.test(k)) ?? pool[0]];
}

export function BrandMark({ brand, size = 18 }: { brand: Brand; size?: number }) {
  const day = logoUrl(brand), night = logoUrl(brand, true);
  if (!day) return null;
  return (
    <picture className="brand-mark" aria-hidden>
      <img className="on-day" src={day} height={size} alt="" />
      <img className="on-night" src={night ?? day} height={size} alt="" />
    </picture>
  );
}
