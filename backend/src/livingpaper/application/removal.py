"""Deleting a class, or the account of a teacher, with everything they hold: the students and their sessions leave with the class
(cascades of the database), the conversations and their alerts are deleted here. The lines of cost stay: they hold no text."""

from livingpaper.application.classes import ClassStore
from livingpaper.application.conversations import ConversationService
from livingpaper.application.teachers import TeacherStore


def remove_class(classes: ClassStore, conversations: ConversationService, class_id: str) -> None:
    conversations.delete_of_class(class_id)
    classes.delete(class_id)
    # What a student wrote between the two lines above.
    conversations.delete_of_class(class_id)


def remove_teacher(teachers: TeacherStore, classes: ClassStore, conversations: ConversationService, teacher_id: str) -> None:
    for classroom in classes.of_teacher(teacher_id):
        remove_class(classes, conversations, classroom.id)
    teachers.delete_account(teacher_id)
