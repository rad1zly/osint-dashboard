// Mock layar "Situasi Ruang Siber" — shape mengikuti /api/situation?hours=24
export const mockIssues = [
  {
    id: 'komdigi-regulasi',
    title: 'Regulasi & kebijakan Komdigi',
    posts_24h: 412, trend_pct: +34.2, sentiment_neg: 0.72, stance_pro: 0.21, stance_kontra: 0.58,
    top_amplifiers: ['PorosZamrud42', 'GemaRakyat18', 'InfoNusantara77', 'SuaraZona25', 'LiniTerang61'],
  },
  {
    id: 'makzul-gibran',
    title: 'Isu makzul Wakil Presiden',
    posts_24h: 286, trend_pct: +12.8, sentiment_neg: 0.54, stance_pro: 0.33, stance_kontra: 0.41,
    top_amplifiers: ['RuangGaruda90', 'AnginMerdeka11', 'GemaPelita55', 'KanalSatu38'],
  },
  {
    id: 'harga-kebutuhan-pokok',
    title: 'Harga kebutuhan pokok & daya beli',
    posts_24h: 193, trend_pct: -4.1, sentiment_neg: 0.61, stance_pro: 0.14, stance_kontra: 0.63,
    top_amplifiers: ['SuaraPanji23', 'ZonaSinar49', 'InfoCendana84'],
  },
  {
    id: 'dpr-drama-komisi',
    title: 'Dinamika DPR & dengar pendapat komisi',
    posts_24h: 154, trend_pct: +6.5, sentiment_neg: 0.48, stance_pro: 0.27, stance_kontra: 0.35,
    top_amplifiers: ['GemaBhinneka32', 'PorosTerang15', 'LiniRakyat71'],
  },
  {
    id: 'bansos-bantuan',
    title: 'Bantuan sosial & distribusi bansos',
    posts_24h: 121, trend_pct: +2.2, sentiment_neg: 0.31, stance_pro: 0.52, stance_kontra: 0.18,
    top_amplifiers: ['KanalPelita66', 'InfoZamrud29', 'SuaraNusantara53'],
  },
  {
    id: 'intelijen-keamanan',
    title: 'Isu intelijen & keamanan siber',
    posts_24h: 87, trend_pct: +21.9, sentiment_neg: 0.44, stance_pro: 0.36, stance_kontra: 0.29,
    top_amplifiers: ['RuangSatu47', 'GemaAngin82'],
  },
];

export function mockSituation(hours = 24) {
  const total = mockIssues.reduce((s, i) => s + i.posts_24h, 0);
  return {
    hours,
    generated: 'mock',
    total_posts_24h: total,
    issues: mockIssues,
  };
}
