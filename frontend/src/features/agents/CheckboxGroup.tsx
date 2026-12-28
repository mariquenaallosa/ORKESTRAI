import { toggle } from '@/features/agents/values'

type CheckboxGroupProps = {
  legend: string
  name: string
  options: { id: string; label: string }[]
  checked: string[]
  onChange: (checked: string[]) => void
}

export function CheckboxGroup({ legend, name, options, checked, onChange }: CheckboxGroupProps) {
  return (
    <fieldset className="flex flex-col gap-1">
      <legend className="mb-1 text-sm font-medium">{legend}</legend>
      {options.length === 0 && <p className="text-xs text-muted-foreground">None available.</p>}
      {options.map((option) => (
        <label key={option.id} className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            name={name}
            checked={checked.includes(option.id)}
            onChange={(event) => onChange(toggle(checked, option.id, event.target.checked))}
          />
          {option.label}
        </label>
      ))}
    </fieldset>
  )
}
