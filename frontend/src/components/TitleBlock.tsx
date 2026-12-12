/** The box in the corner of an engineering drawing that says what the sheet
 * is: here the project, who owns it, where it runs and how long it lasts.
 * It sits in its own band under the drawing, so it never covers a part. */

export interface TitleField {
  label: string;
  value: string;
  /** Set for values you would type or paste, like a hash or an address. */
  code?: boolean;
}

interface Props {
  title: string;
  fields: TitleField[];
}

export default function TitleBlock({ title, fields }: Props) {
  return (
    <aside className="title-block" aria-label="Sheet details">
      <div className="tb-title">{title}</div>
      <dl className="tb-fields">
        {fields.map((f) => (
          <div key={f.label}>
            <dt>{f.label}</dt>
            <dd className={f.code ? "code" : undefined}>{f.value}</dd>
          </div>
        ))}
      </dl>
    </aside>
  );
}
