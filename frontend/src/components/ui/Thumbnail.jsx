import { useEffect, useState } from "react";

/** Alamat gambar kecil untuk foto unggahan; null jika bukan foto unggahan aplikasi. */
export function thumbnailUrl(url) {
  const match = /^(.*\/uploads\/general\/)([^/?#]+)\.\w+$/.exec(url || "");
  return match ? `${match[1]}thumbs/${match[2]}.jpg` : null;
}

/**
 * Gambar kecil pada daftar: memakai thumbnail, dan foto asli jika thumbnail belum ada.
 * Hanya dimuat saat terlihat di layar.
 */
export default function Thumbnail({ src, alt, className }) {
  const small = thumbnailUrl(src);
  const [current, setCurrent] = useState(small || src);

  useEffect(() => setCurrent(small || src), [small, src]);

  return (
    <img src={current} alt={alt} loading="lazy" decoding="async" className={className}
      onError={(event) => {
        if (current !== src) setCurrent(src);
        else event.target.style.display = "none";
      }} />
  );
}
