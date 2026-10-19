import { ReviewCard } from '../components/ReviewCard'
import { useEditor } from './editor-context'

export function ProposalBar() {
  const { review, openReviewDetails } = useEditor()
  if (review === null) {
    return null
  }

  return (
    <div className="sh-proposal">
      <ReviewCard review={review} scenario={review.scenario} onDetails={openReviewDetails} />
    </div>
  )
}
