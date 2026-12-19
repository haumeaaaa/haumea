import type { StatusCounts } from '../types';
import { BanIcon, ClockIcon, LayersIcon, PauseIcon, ShieldIcon, UserCheckIcon } from './Icons';

interface StatsGridProps {
  counts: StatusCounts;
}

export function StatsGrid({ counts }: StatsGridProps) {
  const percent = (value: number): string => {
    if (counts.total === 0) return '0%';
    return `${Math.round((value / counts.total) * 100)}%`;
  };

  const cards = [
    {
      key: 'total',
      label: 'Total de keys',
      value: counts.total,
      hint: 'no cofre local',
      icon: <LayersIcon width={18} height={18} />,
    },
    {
      key: 'active',
      label: 'Ativas',
      value: counts.active,
      hint: `${percent(counts.active)} do total`,
      icon: <ShieldIcon width={18} height={18} />,
    },
    {
      key: 'used',
      label: 'Usadas',
      value: counts.used,
      hint: 'vinculadas a uma conta',
      icon: <UserCheckIcon width={18} height={18} />,
    },
    {
      key: 'inactive',
      label: 'Inativas',
      value: counts.inactive,
      hint: `${percent(counts.inactive)} do total`,
      icon: <PauseIcon width={18} height={18} />,
    },
    {
      key: 'expired',
      label: 'Expiradas',
      value: counts.expired,
      hint: `${percent(counts.expired)} do total`,
      icon: <ClockIcon width={18} height={18} />,
    },
    {
      key: 'revoked',
      label: 'Revogadas',
      value: counts.revoked,
      hint: `${percent(counts.revoked)} do total`,
      icon: <BanIcon width={18} height={18} />,
    },
  ];

  return (
    <section className="stats-grid" aria-label="Estatísticas do cofre">
      {cards.map((card) => (
        <article key={card.key} className={`stat-card stat-${card.key}`}>
          <div className="stat-icon" aria-hidden="true">
            {card.icon}
          </div>
          <div className="stat-body">
            <span className="stat-label">{card.label}</span>
            <strong className="stat-value">{card.value.toLocaleString('pt-BR')}</strong>
            <span className="stat-hint">{card.hint}</span>
          </div>
        </article>
      ))}
    </section>
  );
}
