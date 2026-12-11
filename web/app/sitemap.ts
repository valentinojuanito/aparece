// /sitemap.xml: se arma en cada build, así la fecha de la portada queda al día sin tocar nada a mano.
import type { MetadataRoute } from "next";

export const dynamic = "force-static";

export default function sitemap(): MetadataRoute.Sitemap {
  return [{ url: "https://aparece.com.ar/", lastModified: new Date(), changeFrequency: "monthly", priority: 1 }];
}
