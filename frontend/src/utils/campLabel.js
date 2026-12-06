// Taksonomi 5 kategori klasifikasi aktor ruang siber:
// Memisahkan KATEGORI (simbol + bentuk 3D + warna kategori) dari ENTITAS SPESIFIK (nama/label)
// agar tetap terbaca jelas walau ada puluhan tokoh, partai, NGO, akademisi, dan media.
export const CAMP_CATEGORIES = [
  {
    id: 'patron',
    label: 'Tokoh / Perorangan',
    short: 'Tokoh',
    symbol: '●',
    shape3d: 'Bola',
    color: '#2563eb',
    example: 'Indikasi pengikut <Nama>',
  },
  {
    id: 'party',
    label: 'Partai Politik',
    short: 'Partai',
    symbol: '◆',
    shape3d: 'Berlian',
    color: '#ea580c',
    example: 'Indikasi terafiliasi dengan partai <Nama>',
  },
  {
    id: 'ngo',
    label: 'Komunitas / NGO / Aktivis',
    short: 'Komunitas/NGO',
    symbol: '■',
    shape3d: 'Kubus',
    color: '#7c3aed',
    example: 'Indikasi terafiliasi dengan komunitas <Nama>',
  },
  {
    id: 'academic',
    label: 'Akademisi / Kampus / Riset',
    short: 'Akademisi',
    symbol: '▲',
    shape3d: 'Kerucut',
    color: '#0d9488',
    example: 'Indikasi jaringan akademisi <Nama>',
  },
  {
    id: 'media',
    label: 'Media / Portal Berita',
    short: 'Media',
    symbol: '⬡',
    shape3d: 'Silinder',
    color: '#ca8a04',
    example: 'Indikasi jaringan media <Nama>',
  },
];

export const CATEGORY_BY_ID = Object.fromEntries(CAMP_CATEGORIES.map((c) => [c.id, c]));

export function getCampCategory(campOrType) {
  const rawType =
    typeof campOrType === 'string'
      ? campOrType
      : (campOrType?.type || campOrType?.camp_type || 'patron');
  const key = String(rawType || 'patron').toLowerCase();
  return CATEGORY_BY_ID[key] || CATEGORY_BY_ID.patron;
}

// Warna berbasis KATEGORI (bukan pelangi acak 30 warna) agar visual tidak membingungkan
export function campColor(indexOrCamp = 0) {
  if (typeof indexOrCamp === 'object' && indexOrCamp !== null) {
    return getCampCategory(indexOrCamp).color;
  }
  const cat = CAMP_CATEGORIES[Math.abs(Number(indexOrCamp) || 0) % CAMP_CATEGORIES.length];
  return cat.color;
}

// Format standar label kelompok/kubu di seluruh UI
export function formatCampLabel(camp) {
  if (!camp) return '';
  const raw = String(camp.label || camp.camp_label || camp.id || '').trim();
  if (!raw) return '';
  if (/^indikasi\s/i.test(raw)) return raw;
  const cat = getCampCategory(camp);
  if (cat.id === 'party') {
    return /^partai\s/i.test(raw)
      ? `Indikasi terafiliasi dengan ${raw}`
      : `Indikasi terafiliasi dengan partai ${raw}`;
  }
  if (cat.id === 'ngo') {
    return `Indikasi terafiliasi dengan komunitas ${raw}`;
  }
  if (cat.id === 'academic') {
    return `Indikasi jaringan akademisi ${raw}`;
  }
  if (cat.id === 'media') {
    return `Indikasi jaringan media ${raw}`;
  }
  return `Indikasi pengikut ${raw}`;
}
