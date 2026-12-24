import { STAGES } from './stages';

const StageBadge = ({ stage, label }) => (
    <span className={`inline-flex items-center px-2.5 py-1 rounded-lg border text-[11px] font-bold whitespace-nowrap ${STAGES[stage]?.cls || STAGES.AWAITING_MENTOR.cls}`}>
        {label || stage}
    </span>
);

export default StageBadge;
