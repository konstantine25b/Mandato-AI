// The API answers developers in English; people read Georgian.
const KNOWN: [RegExp, string][] = [
  [/wrong code/, "კოდი არასწორია"],
  [/too many wrong attempts/, "ძალიან ბევრი არასწორი ცდა. დაიცადეთ ერთი წუთი."],
  [/login required|session is required/, "საჭიროა თავიდან შესვლა"],
  [/nothing to approve/, "ეს გადახდა პასუხს აღარ ელოდება"],
  [/approval window has closed/, "პასუხის ვადა გავიდა"],
  [/cannot pay:/, "გადახდა შეუძლებელია: ნებართვა აღარ მოქმედებს"],
  [/not waiting for a signature/, "ეს დავალება დადასტურებას აღარ ელოდება"],
  [/limits changed since they were shown/, "წესები შეიცვალა ჩვენების შემდეგ, გადახედეთ თავიდან"],
  [/deadline has already passed/, "ვადა უკვე გავიდა"],
  [/signed mandate cannot be edited/, "დადასტურებული წესები აღარ იცვლება: გააუქმეთ და შექმენით ახალი"],
  [/only a draft can be sent/, "ეს დავალება უკვე გაგზავნილია"],
  [/card can only be changed/, "ბარათის შეცვლა მხოლოდ თქვენს არჩეულ შესყიდვაზე შეიძლება"],
  [/there is no paid order/, "გადახდილი შეკვეთა არ არის"],
  [/shop cannot be reached/, "მაღაზია ახლა მიუწვდომელია, სცადეთ მოგვიანებით"],
  [/nothing to refund/, "დასაბრუნებელი თანხა არ არის"],
  [/refund must be between/, "დასაბრუნებელი თანხა არასწორია"],
  [/bank refused the refund/, "ბანკმა დაბრუნებაზე უარი თქვა"],
  [/bank is unreachable/, "ბანკი მიუწვდომელია. თავიდან ცდამდე შეამოწმეთ სტატუსი."],
  [/bank did not apply the refund/, "ბანკმა თანხა არ დააბრუნა, სცადეთ თავიდან"],
  [/card declined/, "ბანკმა ბარათზე უარი თქვა"],
  [/bank refused:/, "ბანკმა მოთხოვნა უარყო"],
  [/service unreachable/, "სერვისი მიუწვდომელია"],
];

export function inGeorgian(detail: string): string {
  const found = KNOWN.find(([pattern]) => pattern.test(detail));
  if (!found) return detail;
  const reason = /decline_[a-z_]+/.exec(detail)?.[0];
  return reason ? `${found[1]} (${DECLINES[reason] ?? reason})` : found[1];
}

export const DECLINES: Record<string, string> = {
  decline_not_sufficient_funds: "ბარათზე საკმარისი თანხა არ არის", decline_expired_card: "ბარათს ვადა გაუვიდა",
  decline_restricted_card: "ბარათი შეზღუდულია", decline_suspected_fraud: "ბანკმა საეჭვოდ ჩათვალა",
  decline_general: "ბარათი უარყოფილია",
};
