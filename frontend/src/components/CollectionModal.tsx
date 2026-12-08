import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "../lib/api";
import { COLOR_NAMES, collectionColor } from "../lib/collections";
import type { Collection } from "../lib/types";
import { Button, Field, InlineError, Input, Modal, Textarea, cx } from "./ui";

/** Create (collection = null) or edit a collection. Mount it only while open. */
export function CollectionModal({ collection, onClose, onSaved }: { collection: Collection | null; onClose: () => void; onSaved?: (c: Collection) => void }) {
  const qc = useQueryClient();
  const [name, setName] = useState(collection?.name ?? "");
  const [description, setDescription] = useState(collection?.description ?? "");
  const [color, setColor] = useState(collection?.color && COLOR_NAMES.includes(collection.color) ? collection.color : "ember");
  const save = useMutation({
    mutationFn: () => (collection ? api.collections.update(collection.id, { name: name.trim(), description, color }) : api.collections.create({ name: name.trim(), description, color })),
    onSuccess: (c) => {
      void qc.invalidateQueries({ queryKey: ["collections"] });
      void qc.invalidateQueries({ queryKey: ["dashboard"] });
      onSaved?.(c);
      onClose();
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (name.trim()) save.mutate();
  };
  return (
    <Modal
      open
      onClose={onClose}
      title={collection ? "Edit collection" : "New collection"}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" type="submit" form="collection-form" loading={save.isPending} disabled={!name.trim()}>
            {collection ? "Save" : "Create"}
          </Button>
        </>
      }
    >
      <form id="collection-form" onSubmit={submit} className="space-y-4">
        <Field label="Name" htmlFor="collection-name">
          <Input id="collection-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} required placeholder="e.g. Q3 board papers" />
        </Field>
        <Field label="Description" htmlFor="collection-description" hint="Optional. Helps you remember what belongs here.">
          <Textarea id="collection-description" value={description} onChange={(e) => setDescription(e.target.value)} maxLength={2000} rows={2} />
        </Field>
        <fieldset>
          <legend className="mb-1.5 text-[12.5px] font-medium text-paper-dim">Colour</legend>
          <div className="flex gap-2" role="radiogroup" aria-label="Colour">
            {COLOR_NAMES.map((c) => (
              <button
                key={c}
                type="button"
                role="radio"
                aria-checked={color === c}
                aria-label={c}
                title={c}
                onClick={() => setColor(c)}
                className={cx("size-6 rounded-full border-2 transition-transform", color === c ? "scale-110 border-paper" : "border-transparent hover:scale-105")}
                style={{ background: collectionColor(c) }}
              />
            ))}
          </div>
        </fieldset>
        <InlineError error={save.error} />
      </form>
    </Modal>
  );
}
