import { collection, getDocs, serverTimestamp, setDoc, doc } from "firebase/firestore";
import { auth, db, firebaseConfigured } from "../lib/firebase";

async function reviewCollection() {
  if (!db || !auth?.currentUser) return null;
  const token = await auth.currentUser.getIdTokenResult();
  if (token.claims.reviewer !== true && token.claims.admin !== true) return null;
  return collection(db, "evidenceReviews");
}

export async function loadReviewDecisions() {
  if (!firebaseConfigured || !db || !auth?.currentUser) return {};
  try {
    const reviews = await reviewCollection();
    if (!reviews) return {};
    const snapshot = await getDocs(reviews);
    return Object.fromEntries(snapshot.docs.map((item) => {
      const data = item.data();
      return [item.id, { decision: data.status || "pending", notes: data.reviewerNotes || "" }];
    }));
  } catch (error) {
    // Review decisions remain usable from localStorage when Firestore is offline
    // or rules have not yet been deployed.
    console.warn("Cloud review sync unavailable; keeping local review decisions.", error);
    throw error;
  }
}

export async function saveReviewDecision(evidenceId, status, reviewerNotes = "") {
  const reviews = await reviewCollection();
  if (!firebaseConfigured || !reviews || !auth.currentUser) return false;
  await setDoc(doc(reviews, evidenceId), {
    evidenceId,
    status,
    reviewerId: auth.currentUser.uid,
    reviewerNotes,
    updatedAt: serverTimestamp(),
  }, { merge: true });
  return true;
}
