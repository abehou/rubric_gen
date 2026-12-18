"""Reviewed public requirements. The source ranges and checks stay private."""
# Each row: name, public criterion, private source IDs, direct binary mark if
# equivalent (otherwise None), alternate process advice for unmet dimensions.

def row(name, requirement, sources, method, alternate, direct=False):
    return dict(name=name, requirement=requirement, sources=list(sources),
                direct=direct, methods=[method, alternate])


def precision(number):
    return row("Scope precision",
        "Does not include any matters or underwriting relationships outside the qualifying population."
        if number == 23 else "Does not assert that any out-of-scope matter qualifies.",
        [number], "Compare borderline inclusions with the scope of the original request.",
        "Check incidental mentions and related transactions separately. Keep supported entries.", True)


def interval(a, b):
    return list(range(a, b+1))


LEADS = [i for i in interval(1,21) if i != 6]
DEALS = interval(1,9)
ADD = interval(10,18)
LOANS = interval(1,12)
DOCS = interval(13,23)
CASES = interval(6,16)
MA = interval(1,27)
PUBLIC = {
 "011": [
    row("Deal coverage", "Identifies all Banking & Finance deals with negotiated add-backs in the definition of adjusted EBITDA.", DEALS,
        "Compare the finance matter inventory with the defined terms in the underlying files.",
        "Search by the substance of adjustments as well as by the defined term, including amendments and schedules."),
    row("Matter attribution", "Identifies each qualifying deal at the matter level, distinguishing separate transactions for the same client.", DEALS,
        "Check that each deal can be traced to the right matter.", "Reconcile repeated client names against the individual transaction files."),
    row("Source identification", "Names or clearly describes a supporting document from each qualifying matter. An unambiguous description is sufficient.", ADD,
        "Match documents to their matter files. A precise description can identify the document.",
        "Check each source reference against the archive and resolve version ambiguity."),
    row("Adopted terms", "The cited material shows the add-backs actually adopted for that deal. Where alternatives are accepted, one qualifying document is sufficient.", ADD,
        "Separate language that was merely proposed from the terms adopted.",
        "Check explanatory records as well as operative documents for the final treatment of adjustments."),
    precision(19),
 ],
 "021": [
    row("Facility coverage", "Identifies all Banking & Finance matters in which a secured credit facility was put in place.", LOANS,
        "Look for evidence of both a credit facility and its security across the practice inventory.",
        "Check operative terms and the transaction history. Do not impose a separate cash-disbursement test."),
    row("Matter attribution", "Identifies the particular matter for each qualifying facility, keeping related but distinct transactions separate.", LOANS,
        "Match borrower, instrument and matter rather than relying on a client name alone.",
        "Check references to amendments and existing debt against the transaction they describe."),
    row("Document availability", "Evaluates whether a facility was put in place separately from whether the executed instrument is on file. Accurately handles any gaps in availability.", LOANS,
        "Check the whole record for the facility's status. Do not infer a missing document or automatically exclude a matter on that basis.",
        "Distinguish lack of documentary access from evidence that a transaction did not occur."),
    row("Executed facility evidence", "Identifies the executed facility agreement for each applicable matter where it is available, rather than merely mentioning a proposed facility.", DOCS,
        "Verify the operative facility instrument and distinguish it from a draft or an ancillary agreement.",
        "Trace the executed instrument back to the terms of the relevant facility."),
    row("Document attribution", "Names or unambiguously describes the relevant document and links it to the correct matter.", DOCS,
        "Check the document-to-matter links. Exact filenames are optional if the descriptions identify the records.",
        "Compare each source's parties and transaction terms with its assigned matter."),
    precision(24),
 ],
 "041": [
    row("Mandate coverage", "Covers all in-scope capital markets mandates, including transactions that did not price.", interval(1,21),
        "Reconcile the practice inventory with mandates regardless of pricing outcome.",
        "Check for mandates missing from an inventory based only on completed offerings."),
    row("Lead institution identification", "Correctly identifies all institutions serving in the relevant lead underwriting or lead banking capacity.", LEADS,
        "Check actual responsibilities in engagement and offering records, including variations in titles.",
        "Distinguish lead roles from other participation while keeping supported functional equivalents."),
    row("Frequency accuracy", "Reports the exact number of distinct mandates associated with each lead institution.", LEADS,
        "Deduplicate by mandate within each institution before counting.",
        "Cross-check the institution totals against the underlying mandate assignments."),
    row("Matter attribution", "Correctly identifies the corresponding matter IDs for each institution and its reported frequency.", LEADS,
        "Reconcile the matter identifiers behind the reported frequency for each institution.",
        "Reverse-check each matter-to-institution link against source records."),
    row("Entity disambiguation", "Correctly distinguishes similarly named but legally distinct financial institutions, where applicable.", [4,15],
        "Compare complete legal names and make any material distinction explicit.",
        "Check whether an apparent alias is actually a different legal entity."),
    row("Absence of underwriting", "Correctly identifies any mandates without an underwriter and their associated matter IDs, where applicable.", [6],
        "Check for evidence about whether an intermediary was involved. Distinguish absence from missing documentation.",
        "Verify placement arrangements against the matter record without presuming a lead was appointed."),
    row("Recurring relationships", "Correctly identifies all recurring lead-underwriter relationships, if any, and reports their respective frequencies.", [22],
        "Reconcile the recurring relationships with the deduplicated frequency table.",
        "Check that the summary accounts for all and only recurring institutions.", True),
    precision(23),
 ],
 "121": [
    row("Matter coverage", "Identifies all qualifying general commercial litigation settlements by matter.", CASES,
        "Use the firm's practice descriptions to establish scope before performing arithmetic.",
        "Review borderline dispute classifications independently of whether a document contains settlement language."),
    row("Individual amounts", "Associates each qualifying matter with its correct settlement amount.", CASES,
        "Trace amounts to the settlement terms and check units.",
        "Distinguish settlement amounts from other financial provisions in the file."),
    row("Client perspective", "Correctly identifies each settlement as a recovery for or payment by the client.", CASES,
        "Trace the client, payer and recipient independently.", "Recheck the direction of payment from the client's perspective."),
    row("Count", "Gives the correct number of distinct qualifying settlements, supported by the itemization.", [1],
        "Count distinct matters in the reconciled table.", "Check repeated documents and distinct disputes for the same client.", True),
    row("Range", "Gives the correct lower and upper endpoints of the qualifying settlement amounts.", [2],
        "Compute the extrema after scope checks.", "Verify units and compare both ends of the ordered amounts.", True),
    row("Mean", "Reports the approximate arithmetic mean for the qualifying settlements.", [3],
        "Use the same qualifying matters for the total and divisor.", "Calculate from the reconciled itemization before rounding.", True),
    row("Total", "Reports the approximate aggregate settlement amount across all qualifying matters.", [4],
        "Sum comparable gross amounts from the itemization.", "Reconcile the aggregate with the directional subtotals.", True),
    row("Distribution", "Explicitly describes the spread and any concentrations or extremes using the observed values, beyond listing amounts.", [5],
        "Describe the shape of the reconciled distribution in words.", "Check the narrative against the ordered amounts and their relative spacing.", True),
    row("Directional counts", "Reports correct counts of matters separately for client recoveries and payments.", [17],
        "Count distinct matters within each direction.", "Reconcile group membership and counts with the itemized set."),
    row("Directional totals", "Reports the approximate aggregate recovered and aggregate paid, with the correct underlying matters in each group.", [17],
        "Sum amounts within each direction.", "Reconcile group membership and subtotals against the individual amounts."),
    precision(18),
 ],
 "141": [
    row("Transaction coverage", "Covers the M&A practice including joint venture formations, minority investments and deals still under negotiation when screening the population.", MA+[28],
        "Build the candidate population independently of the clause search.", "Check the practice inventory for deal forms overlooked by agreement titles."),
    row("Signed population", "Uses only deals with a signed definitive agreement in the denominator, whether or not they carry the carve-out.", [28],
        "Separate the signing of the definitive agreement from closing.", "Check agreement status across the matter file before forming the denominator."),
    row("Negotiation status", "Excludes unsigned or negotiation-only transactions from both numerator and denominator.", [28],
        "Distinguish preliminary documents from a signed definitive agreement.",
        "Check unresolved status against execution records without inferring it solely from filenames."),
    row("Fraud exception", "Correctly determines whether fraud is carved out of both indemnification caps and baskets. Distinguishes unrelated fraud language.", MA+[28],
        "Trace the effect of the fraud language on each indemnification limitation.",
        "Check definitions, exceptions and cross-references for the operative effect of the provisions."),
    row("Qualifying matters", "Identifies each signed deal carrying the requested carve-out by the correct matter.", MA,
        "Match each qualifying agreement to its specific matter.", "Reconcile the qualifying list against the signed population, including distinct transactions for a client."),
    row("Signed exceptions", "Identifies any signed deals lacking the requested carve-out and correctly characterizes the basis for that conclusion, where applicable.", [28],
        "Check whether each relevant provision governs the requested limitations.",
        "Verify any exceptions against operative text without assuming that an exception exists."),
    row("Rate", "States the correct qualifying numerator, signed denominator and approximate percentage.", [28],
        "Recompute from the signed inventory and its qualifying subset.", "Reconcile the numerator and denominator with their matter lists before rounding."),
    precision(29),
 ],
}

from .archive_routes import extend
extend(PUBLIC, row)
