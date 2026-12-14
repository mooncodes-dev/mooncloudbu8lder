interface Point {
  key: string;
  label: string;
  minutes: number;
}

export default function Chart({ data, goal }: { data: Point[]; goal: number }) {
  const width = 560;
  const height = 190;
  const pad = 28;
  const max = Math.max(goal, ...data.map((d) => d.minutes), 60);
  const barW = (width - pad * 2) / data.length - 14;

  return (
    <svg className="chart" viewBox={`0 0 ${width} ${height}`} role="img" aria-label="최근 7일 학습 시간 막대 차트">
      {[0.25, 0.5, 0.75, 1].map((ratio) => (
        <line key={ratio} x1={pad} x2={width - pad} y1={height - pad - (height - pad * 2) * ratio}
          y2={height - pad - (height - pad * 2) * ratio} className="grid" />
      ))}
      {data.map((d, i) => {
        const h = Math.max(2, ((height - pad * 2) * d.minutes) / max);
        const x = pad + i * ((width - pad * 2) / data.length) + 7;
        return (
          <g key={d.key}>
            <rect x={x} y={height - pad - h} width={barW} height={h} rx="3"
              className={d.label === '오늘' ? 'bar today' : 'bar'}>
              <title>{`${d.label} ${Math.floor(d.minutes / 60)}시간 ${d.minutes % 60}분`}</title>
            </rect>
            <text x={x + barW / 2} y={height - pad + 16} textAnchor="middle" className="axis">{d.label}</text>
            {d.minutes > 0 && (
              <text x={x + barW / 2} y={height - pad - h - 6} textAnchor="middle" className="value">
                {Math.round(d.minutes / 6) / 10}h
              </text>
            )}
          </g>
        );
      })}
      <line x1={pad} x2={width - pad} y1={height - pad} y2={height - pad} className="axis-line" />
    </svg>
  );
}
