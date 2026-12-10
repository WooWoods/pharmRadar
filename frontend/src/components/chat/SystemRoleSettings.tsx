import { X } from 'lucide-react';
import { useId } from 'react';

export function SystemRoleSettings({
  systemRole,
  onSystemRoleChange,
  temperature,
  onTemperatureChange,
}: {
  systemRole: string;
  onSystemRoleChange: (value: string) => void;
  temperature: number;
  onTemperatureChange: (value: number) => void;
}) {
  const roleId = useId();
  const temperatureId = useId();

  return (
    <div className="shrink-0 px-4 py-3 border-b border-hairline-border bg-lab-canvas flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <div className="flex items-center justify-between">
          <label htmlFor={roleId} className="text-[12px] font-medium text-slate-ink">
            系统角色
          </label>
          {systemRole ? (
            <button
              type="button"
              onClick={() => onSystemRoleChange('')}
              className="inline-flex items-center gap-1 text-[12px] text-slate-muted hover:text-slate-ink"
            >
              <X className="w-3 h-3" strokeWidth={1.5} />
              <span>清除</span>
            </button>
          ) : null}
        </div>
        <textarea
          id={roleId}
          value={systemRole}
          onChange={(event) => onSystemRoleChange(event.target.value)}
          rows={3}
          placeholder="例如：你是一位专注于肿瘤药物研发的助手，回答尽量简洁并给出依据。"
          className="w-full resize-none rounded border border-hairline-border bg-panel-white px-2.5 py-2 text-[13px] leading-[20px] text-slate-ink outline-none focus:border-deep-teal placeholder:text-slate-muted"
        />
        <p className="text-[11px] text-slate-muted">作为每次对话的首条指令发送，留空则不发送。</p>
      </div>

      <div className="flex flex-col gap-1">
        <div className="flex items-center justify-between">
          <label htmlFor={temperatureId} className="text-[12px] font-medium text-slate-ink">
            温度
          </label>
          <output htmlFor={temperatureId} className="text-[12px] text-slate-muted tabular-nums">
            {temperature.toFixed(2)}
          </output>
        </div>
        <input
          id={temperatureId}
          type="range"
          min={0}
          max={2}
          step={0.01}
          value={temperature}
          onChange={(event) => onTemperatureChange(Number(event.target.value))}
          className="w-full accent-deep-teal"
        />
        <div className="flex justify-between text-[11px] text-slate-muted">
          <span>严谨 0</span>
          <span>发散 2</span>
        </div>
      </div>
    </div>
  );
}
