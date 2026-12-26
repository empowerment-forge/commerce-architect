// The workspace owns this cache so area navigation can keep a live proof.
export function createProductCommerceProof() {
  let proof: string | null = null;
  let expiresAt = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;

  function clear() {
    proof = null;
    expiresAt = 0;
    clearTimeout(timer);
  }

  return {
    clear,
    read() {
      if (Date.now() >= expiresAt) clear();
      return proof;
    },
    save(value: string, deadline: number) {
      clear();
      if (deadline <= Date.now()) return;
      proof = value;
      expiresAt = deadline;
      timer = setTimeout(clear, deadline - Date.now());
    },
  };
}

export type ProductCommerceProof = ReturnType<typeof createProductCommerceProof>;

export type PasswordCooldown = { deadline: number; fallback: boolean };
