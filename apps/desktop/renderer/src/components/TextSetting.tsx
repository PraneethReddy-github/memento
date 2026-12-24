import { Field, Input } from "@memento/ui";
import { useState, type ReactNode } from "react";

/** Saves when the field is left, so that half-typed addresses are never applied. */
export function TextSetting({
  label,
  hint,
  value,
  onSave,
  type = "text",
  className,
  placeholder,
}: {
  label: string;
  hint?: ReactNode;
  value: string;
  onSave: (value: string) => void;
  type?: string;
  className?: string;
  placeholder?: string;
}) {
  const [text, setText] = useState(value);
  const [last, setLast] = useState(value);
  if (last !== value) {
    setLast(value);
    setText(value);
  }
  const commit = (): void => {
    if (text.trim() !== value) onSave(text.trim());
  };
  return (
    <Field label={label} hint={hint}>
      {(p) => (
        <Input
          {...p}
          type={type}
          placeholder={placeholder}
          {...(className ? { className } : {})}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => e.key === "Enter" && commit()}
        />
      )}
    </Field>
  );
}
